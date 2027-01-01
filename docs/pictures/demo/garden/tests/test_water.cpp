#include <cassert>

#include "garden/water.hpp"

int main()
{
    std::vector<garden::Bed> beds = garden::kitchen_garden();

    const double used = garden::spend_day(beds, {28.0, 0.0});

    assert(used > 0.0);
    for (const garden::Bed& bed : beds)
        assert(!garden::is_thirsty(bed));
}
