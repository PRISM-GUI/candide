#include <cstdio>

#include "garden/water.hpp"

int main()
{
    std::vector<garden::Bed> beds = garden::kitchen_garden();
    const std::vector<garden::Day> week = {
        {18.0, 0.0}, {21.5, 0.0}, {24.0, 1.5}, {19.0, 8.0}, {17.5, 2.0}, {22.0, 0.0}, {26.0, 0.0},
    };

    double total = 0.0;
    for (std::size_t day = 0; day < week.size(); ++day) {
        const double used = garden::spend_day(beds, week[day]);
        total += used;
        std::printf("day %zu: %5.1f litres\n", day + 1, used);
    }
    std::printf("the week: %.1f litres\n", total);
}
