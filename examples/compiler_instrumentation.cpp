#include <cyclemeter/compiler.h>
#include <cyclemeter/report.h>

#include <iostream>

/// Abstract example interface defining the polymorphic operation evaluated by the instrumented driver and
/// its measurement harness.
class Operation
{
public:
    /// Supply a virtual destruction point so a derived operation can be deleted through a base pointer.
    virtual ~Operation() = default;
    /// Pure virtual worker overridden by each concrete Operation to transform an input integer, giving
    /// evaluate a uniform polymorphic entry point for dispatch.
    virtual int run(int input) const = 0;
};

/// Final concrete Operation that adds a fixed amount, used by the example to demonstrate instrumented
/// constructor, destructor and run samples.
class Increment final : public Operation
{
public:
    /// Stores the increment amount and is annotated so the instrumentation pass measures the constructor
    /// body each time an Increment is created.
    CYCLEMETER_FUNCTION("Increment::constructor")
    explicit Increment(int amount)
        : amount_(amount)
    {
    }

    /// Label the defaulted destructor so the pass can instrument its emitted definition.
    CYCLEMETER_FUNCTION("Increment::destructor")
    ~Increment() override = default;

    /// Add the stored increment to the argument. The annotation separates work reached by virtual dispatch
    /// from time in evaluate.
    CYCLEMETER_FUNCTION("Increment::run")
    int run(int input) const override { return input + amount_; }

private:
    int amount_;
};

/// Instrumented example entry point that clamps negative inputs to zero and otherwise forwards to the
/// polymorphic Operation reference.
CYCLEMETER_FUNCTION("evaluate")
int evaluate(const Operation& operation, int input)
{
    if (input < 0)
        return 0;
    return operation.run(input);
}

/// Example driver that builds an Increment, evaluates it with a negative and a positive input, then writes
/// the collected text report to stdout.
int main()
{
    {
        const Increment increment(3);
        std::cout << evaluate(increment, -1) << '\n';
        std::cout << evaluate(increment, 10) << '\n';
    }
    cyclemeter::write_text_report(std::cout, cyclemeter::collect_report());
}
