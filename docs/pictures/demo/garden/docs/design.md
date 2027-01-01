# How a day goes

Each day, the rain falls first, then the sun dries the soil. What is still thirsty gets water.

```mermaid
flowchart LR
    weather([Day]) --> sun[dry_out]
    sun --> thirsty{is_thirsty?}
    thirsty -->|yes| pour[litres_needed]
    thirsty -->|no| done([next bed])
    pour --> done
```

## The beds

| Plant        | Area | Moisture at first |
| ------------ | ---: | ----------------: |
| tomatoes     |  4.0 |              0.62 |
| beans        |  3.5 |              0.48 |
| lettuce      |  2.0 |              0.71 |
| carrots      |  2.5 |              0.55 |
| strawberries |  1.5 |              0.39 |
