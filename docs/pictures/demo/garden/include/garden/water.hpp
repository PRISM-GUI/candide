#pragma once

#include <vector>

#include "garden/bed.hpp"

namespace garden {

/// What the weather brings on one day.
struct Day {
    double temperature;  ///< in degrees Celsius
    double rain;         ///< in millimetres
};

/// Litres to pour on a bed so that its soil is moist again.
double litres_needed(const Bed& bed);

/// Rain, then sun, then the watering can. Returns the litres used.
double spend_day(std::vector<Bed>& beds, const Day& day);

/// The water that the next `days` of the forecast bring, in millimetres.
double rain_ahead(const std::vector<Day>& forecast, std::size_t from, std::size_t days);

}  // namespace garden
