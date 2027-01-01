# %% Read the year
from pathlib import Path

from rainfall.readings import read
from rainfall.smooth import running_mean

readings = read(Path(__file__).parent / "data" / "rain.csv")
temperatures = [reading.temperature for reading in readings]
len(readings), max(temperatures)

# %% Plot the temperature
import matplotlib.pyplot as plt

fig, axes = plt.subplots(figsize=(6, 3))
axes.plot(temperatures, linewidth=0.6)
axes.plot(running_mean(temperatures, 31))
axes.set_ylabel("degrees");
