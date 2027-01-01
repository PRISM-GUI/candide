#include "garden/bed.hpp"

#include <algorithm>

namespace garden {

constexpr double thirsty_below = 0.35;

std::vector<Bed> kitchen_garden()
{
    return {
        {"tomatoes", 4.0, 0.62},
        {"beans", 3.5, 0.48},
        {"lettuce", 2.0, 0.71},
        {"carrots", 2.5, 0.55},
        {"strawberries", 1.5, 0.39},
    };
}

bool is_thirsty(const Bed& bed)
{
    return bed.moisture < thirsty_below;
}

void dry_out(Bed& bed, double temperature)
{
    const double loss = std::max(0.0, temperature - 5.0) * 0.006;
    bed.moisture = std::max(0.0, bed.moisture - loss);
    bed.days_dry = is_thirsty(bed) ? bed.days_dry + 1 : 0;
}

}  // namespace garden
