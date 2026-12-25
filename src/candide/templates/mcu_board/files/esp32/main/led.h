#pragma once

#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

void led_start(void);
void led_light(bool lit);

#ifdef __cplusplus
}
#endif
