# How a day goes

Each day, the rain falls first, then the sun dries the soil. What is still thirsty gets water.

```mermaid
flowchart LR
    weather([Day]) --> rain[add the rain]
    rain --> sun[dry_out]
    sun --> thirsty{is_thirsty?}
    thirsty -->|yes| pour[litres_needed]
    thirsty -->|no| done([next bed])
    pour --> done
```

## Numbers

| Plant        | Area | Litres in a dry week |
| ------------ | ---: | -------------------: |
| tomatoes     |  4.0 |                   38 |
| beans        |  3.5 |                   33 |
| strawberries |  1.5 |                   14 |
