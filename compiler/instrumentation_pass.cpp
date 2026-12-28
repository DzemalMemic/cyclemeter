#include "instrumentation_abi.h"

#include <llvm/ADT/DenseMap.h>
#include <llvm/Analysis/ValueTracking.h>
#include <llvm/Demangle/Demangle.h>
#include <llvm/IR/Constants.h>
#include <llvm/IR/IRBuilder.h>
#include <llvm/IR/InstIterator.h>
#include <llvm/IR/MDBuilder.h>
#include <llvm/IR/Module.h>
#include <llvm/Passes/PassBuilder.h>
#include <llvm/Passes/PassPlugin.h>
#include <llvm/TargetParser/Triple.h>
#include <llvm/Transforms/Utils/BasicBlockUtils.h>
#include <llvm/Transforms/Utils/EscapeEnumerator.h>

#include <cstdlib>
#include <memory>

using namespace llvm;

namespace
{
constexpr StringLiteral annotation_prefix = "cyclemeter.function:";
constexpr StringLiteral instrumented_attribute = "cyclemeter.instrumented";

/// Reject attributes and call sites incompatible with these hooks, such as naked functions, returns_twice
/// and musttail calls, before changing the IR.
bool can_instrument(const Function& function)
{
    if (function.hasFnAttribute(Attribute::Naked) || function.hasFnAttribute(Attribute::ReturnsTwice) ||
        function.doesNotReturn() || function.onlyReadsMemory() ||
        function.hasFnAttribute(Attribute::Speculatable) ||
        function.hasFnAttribute(Attribute::PresplitCoroutine))
        return false;

    for (const auto& instruction : instructions(function))
    {
        const auto* call = dyn_cast<CallBase>(&instruction);
        if (call != nullptr && (call->isMustTailCall() || call->hasFnAttr(Attribute::ReturnsTwice)))
            return false;
    }
    return true;
}

// Clang can emit a complete-object wrapper that forwards to a base-object
// constructor or destructor. Only instrument the body for that source signature.
bool forwards_to_structor(const Function& function, StringRef label,
                          const DenseMap<const Function*, StringRef>& selected)
{
    for (const auto& instruction : instructions(function))
    {
        const auto* call = dyn_cast<CallBase>(&instruction);
        if (call == nullptr)
            continue;
        const auto* target = dyn_cast<Function>(call->getCalledOperand()->stripPointerCastsAndAliases());
        if (target == nullptr || target == &function)
            continue;
        const auto match = selected.find(target);
        if (match == selected.end() || match->second != label)
            continue;

        ItaniumPartialDemangler original, forwarded;
        if (original.partialDemangle(function.getName().data()) || !original.isCtorOrDtor() ||
            forwarded.partialDemangle(target->getName().data()) || !forwarded.isCtorOrDtor())
            continue;
        const std::unique_ptr<char, decltype(&std::free)> original_name(
            original.finishDemangle(nullptr, nullptr), &std::free);
        const std::unique_ptr<char, decltype(&std::free)> forwarded_name(
            forwarded.finishDemangle(nullptr, nullptr), &std::free);
        if (original_name && forwarded_name && StringRef(original_name.get()) == forwarded_name.get())
            return true;
    }
    return false;
}

/// Allocate aligned state, acquire the cached region or resolve a miss, then emit enter at the start and
/// leave at each exit reported by EscapeEnumerator.
void instrument(Function& function, StringRef label)
{
    auto& module = *function.getParent();
    IRBuilder<> entry(&*function.getEntryBlock().getFirstInsertionPt());
    auto* ptr = entry.getPtrTy();
    auto* state = entry.CreateAlloca(entry.getIntNTy(cyclemeter::compiler_detail::state_size * 8), nullptr,
                                     "cyclemeter.state");
    state->setAlignment(Align(cyclemeter::compiler_detail::state_alignment));

    auto* cache = new GlobalVariable(module, ptr, false, GlobalValue::PrivateLinkage,
                                     ConstantPointerNull::get(ptr), "cyclemeter.region");
    // Keep the function's own static stack allocations where LLVM can promote them.
    entry.SetInsertPoint(&*function.getEntryBlock().getFirstNonPHIOrDbgOrAlloca());
    auto* cached = entry.CreateLoad(ptr, cache, "cyclemeter.cached_region");
    cached->setAtomic(AtomicOrdering::Acquire);
    cached->setAlignment(module.getDataLayout().getPointerABIAlignment(0));
    auto* missing = entry.CreateIsNull(cached);
    auto* scope_start = &*entry.GetInsertPoint();
    auto* cache_miss = SplitBlockAndInsertIfThen(missing, scope_start, false,
                                                 MDBuilder(module.getContext()).createBranchWeights(1, 1024));

    IRBuilder<> miss(cache_miss);
    auto resolve =
        module.getOrInsertFunction("cyclemeter_compiler_resolve_v2", ptr, ptr, ptr, entry.getInt64Ty());
    auto* resolved =
        miss.CreateCall(resolve, {cache, miss.CreateGlobalString(label), miss.getInt64(label.size())});
    resolved->setDoesNotThrow();

    entry.SetInsertPoint(scope_start);
    auto* region = entry.CreatePHI(ptr, 2, "cyclemeter.active_region");
    region->addIncoming(cached, cached->getParent());
    region->addIncoming(resolved, cache_miss->getParent());
    auto enter = module.getOrInsertFunction("cyclemeter_compiler_enter_v2", entry.getVoidTy(), ptr, ptr);
    auto leave = module.getOrInsertFunction("cyclemeter_compiler_leave_v2", entry.getVoidTy(), ptr, ptr);
    entry.CreateCall(enter, {state, region})->setDoesNotThrow();

    EscapeEnumerator exits(function, "cyclemeter.unwind");
    while (auto* exit = exits.Next())
        exit->CreateCall(leave, {state, region})->setDoesNotThrow();
    function.addFnAttr(instrumented_attribute);
}

/// Find eligible annotated definitions and insert paired runtime hooks so each selected function can be
/// measured without manual scopes.
class InstrumentationPass : public PassInfoMixin<InstrumentationPass>
{
public:
    /// Walks the global annotations array to collect labelled functions, emits errors for unsupported
    /// targets or conflicting labels, then instruments each selected function in module order so emitted IR
    /// stays deterministic.
    PreservedAnalyses run(Module& module, ModuleAnalysisManager&)
    {
        auto* global = module.getGlobalVariable("llvm.global.annotations");
        const auto* annotations = global != nullptr && global->hasInitializer()
                                      ? dyn_cast<ConstantArray>(global->getInitializer())
                                      : nullptr;
        if (annotations == nullptr)
            return PreservedAnalyses::all();

        const Triple target(module.getTargetTriple());
        DenseMap<const Function*, StringRef> selected;
        for (unsigned index = 0; index < annotations->getNumOperands(); ++index)
        {
            const auto* annotation =
                dyn_cast_or_null<ConstantStruct>(annotations->getAggregateElement(index));
            if (annotation == nullptr || annotation->getNumOperands() < 2)
                continue;
            StringRef label;
            if (!getConstantStringInfo(annotation->getAggregateElement(1U), label) ||
                !label.consume_front(annotation_prefix))
                continue;
            auto* function =
                dyn_cast<Function>(annotation->getAggregateElement(0U)->stripPointerCastsAndAliases());
            if (function == nullptr || function->isDeclaration() ||
                function->hasFnAttribute(instrumented_attribute))
                continue;
            if (label.empty() || !(target.isOSLinux() || target.isMacOSX()) || !can_instrument(*function))
            {
                module.getContext().emitError("Cyclemeter cannot instrument " + function->getName());
                continue;
            }
            auto [existing, inserted] = selected.try_emplace(function, label);
            if (!inserted && existing->second != label)
                module.getContext().emitError("Conflicting Cyclemeter labels on " + function->getName());
        }
        // Use module order so the generated IR is deterministic.
        for (auto& function : module)
        {
            const auto match = selected.find(&function);
            if (match != selected.end() && !forwards_to_structor(function, match->second, selected))
                instrument(function, match->second);
        }
        return selected.empty() ? PreservedAnalyses::all() : PreservedAnalyses::none();
    }
};
}  // namespace

/// Register the module pass at the pipeline start so instrumentation is inserted before subsequent
/// optimization and inlining.
extern "C" LLVM_ATTRIBUTE_WEAK PassPluginLibraryInfo llvmGetPassPluginInfo()
{
    // Receive LLVM's pass builder when the plugin loads and register the instrumentation callback.
    return {LLVM_PLUGIN_API_VERSION, "Cyclemeter", LLVM_VERSION_STRING, [](PassBuilder& builder)
            {
                // Add the module pass at pipeline start so it can process annotations before later
                // optimization.
                builder.registerPipelineStartEPCallback([](ModulePassManager& passes, OptimizationLevel)
                                                        { passes.addPass(InstrumentationPass{}); });
            }};
}
