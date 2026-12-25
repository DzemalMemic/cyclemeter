#include <cyclemeter/compiler.h>
#include <cyclemeter/report.h>

#include <iostream>

class Operation
{
public:
    virtual ~Operation() = default;
    virtual int run(int input) const = 0;
};

class Increment final : public Operation
{
public:
    CYCLEMETER_FUNCTION("Increment::constructor")
    explicit Increment(int amount)
        : amount_(amount)
    {
    }

    CYCLEMETER_FUNCTION("Increment::destructor")
    ~Increment() override = default;

    CYCLEMETER_FUNCTION("Increment::run")
    int run(int input) const override { return input + amount_; }

private:
    int amount_;
};

CYCLEMETER_FUNCTION("evaluate")
int evaluate(const Operation& operation, int input)
{
    if (input < 0)
        return 0;
    return operation.run(input);
}

int main()
{
    {
        const Increment increment(3);
        std::cout << evaluate(increment, -1) << '\n';
        std::cout << evaluate(increment, 10) << '\n';
    }
    cyclemeter::write_text_report(std::cout, cyclemeter::collect_report());
}
