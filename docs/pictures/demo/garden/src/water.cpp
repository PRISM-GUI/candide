#include "garden/water.hpp"

#include <algorithm>

namespace garden {

constexpr double moist = 0.6;
constexpr double litres_per_square_metre = 20.0;

double litres_needed(const Bed& bed)
{
    return std::max(0.0, moist - bed.moisture) * bed.area * litres_per_square_metre;
}

double spend_day(std::vector<Bed>& beds, const Day& day)
{
    double used = 0.0;
    for (Bed& bed : beds) {
        bed.moisture = std::min(1.0, bed.moisture + day.rain * 0.02);
        dry_out(bed, day.temperature);
        if (is_thirsty(bed)) {
            const double litres = litres_needed(bed);
            bed.moisture = moist;
            used += litres;
        }
    }
    return used;
}

double rain_ahead(const std::vector<Day>& forecast, std::size_t from, std::size_t days)
{
    const Day* next = forecast.data() + from;
    double total = 0.0;
    for (std::size_t day = 0; day <= days; ++day)
        total += next[day].rain;
    return total;
}

}  // namespace garden
