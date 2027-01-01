#pragma once

#include <string>
#include <vector>

namespace garden {

/// A bed of the garden and the water its soil holds.
struct Bed {
    std::string plant;
    double area;      ///< in square metres
    double moisture;  ///< 0 is dust, 1 is mud
    int days_dry = 0;
};

/// The beds of a small kitchen garden in spring.
std::vector<Bed> kitchen_garden();

/// Whether the plant would suffer if nobody waters it today.
bool is_thirsty(const Bed& bed);

/// One warm day: the soil loses a part of its water.
void dry_out(Bed& bed, double temperature);

}  // namespace garden
