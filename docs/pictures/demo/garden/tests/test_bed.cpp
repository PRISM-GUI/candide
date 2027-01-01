#include <cassert>

#include "garden/bed.hpp"

int main()
{
    garden::Bed bed{"beans", 3.5, 0.40};
    assert(!garden::is_thirsty(bed));

    garden::dry_out(bed, 30.0);

    assert(garden::is_thirsty(bed));
    assert(bed.days_dry == 1);
}
