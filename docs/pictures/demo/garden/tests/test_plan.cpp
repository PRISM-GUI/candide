#include <cstdio>

#include "garden/water.hpp"

int main()
{
    const std::vector<garden::Day> forecast = {{18.0, 2.0}, {17.0, 5.0}, {21.0, 0.5}};

    std::printf("rain ahead: %.1f mm\n", garden::rain_ahead(forecast, 0, 3));
}
