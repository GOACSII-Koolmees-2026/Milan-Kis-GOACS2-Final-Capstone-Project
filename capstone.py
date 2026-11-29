import csv, os, zipfile
from bokeh.plotting import figure, show
from bokeh.models import GeoJSONDataSource, LinearColorMapper, LogColorMapper, ColorBar, LogTicker
from bokeh.layouts import row, column
from bokeh.palettes import Reds256 as colors # Red pallete
from urllib.request import urlretrieve, build_opener, install_opener
from tqdm.auto import tqdm
import geopandas as gpd
import pandas as pd
import numpy as np

path = os.path.dirname(os.path.realpath(__file__))
cache_folder = "cache"
map_cache = f"{path}/{cache_folder}/ne_110m_admin_0_countries.zip"
co2_cache = f"{path}/{cache_folder}/IEA_EDGAR_CO2_m_1970_2025.xlsx"
temp_cache = f"{path}/{cache_folder}/average-monthly-surface-temperature.csv"

progress_bar = None
def progress(block:int, block_size:int, total:int):
    global progress_bar
    if progress_bar is None:
        progress_bar = tqdm(total=total, unit="B", unit_scale=True)
    progress_bar.update(block_size)
    
    if block * block_size >= total: # Auto reset the progress bar
        progress_bar.close()
        progress_bar = None

def get_file(url:str, filepath:str=None, unzip:bool=False, to_extract:list[str]=None, opener:bool=False):
    if not filepath:
        filepath = f"{path}/{cache_folder}/{url.split('/')[-1]}"
        filepath = filepath.partition("?")[0]
    if opener:
        opener = build_opener()
        opener.addheaders = [("User-Agent", "Capstone Data Get/1.0")]
        install_opener(opener)
    urlretrieve(url, filepath, reporthook=progress)

    if unzip and to_extract and filepath.endswith(".zip"):
        if not os.path.exists(f"{path}/{cache_folder}"):
            os.mkdir(f"{path}/{cache_folder}")

        with zipfile.ZipFile(filepath, "r") as z:
            for file in to_extract:
                z.extract(file, f"{path}/{cache_folder}")

def get_caches():
    if not os.path.exists(f"{path}/{cache_folder}"):
        os.mkdir(f"{path}/{cache_folder}")

    if not os.path.isfile(co2_cache):
        print(f"CO2 cache file doesn't exist in {co2_cache}, creating a new one.")
        url = "https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/EDGAR/datasets/EDGAR_2026_GHG/IEA_EDGAR_CO2_m_1970_2025.zip"
        get_file(url, unzip=True, to_extract=["IEA_EDGAR_CO2_m_1970_2025.xlsx"])

    if not os.path.isfile(temp_cache):
        print(f"Temperature cache file doesn't exist in {temp_cache}, creating a new one.")
        url = "https://ourworldindata.org/grapher/average-monthly-surface-temperature.csv?v=1&csvType=full&useColumnShortNames=false"
        get_file(url, opener=True)

    if not os.path.isfile(map_cache):
        print(f"Map cache file doesn't exist in {map_cache}, creating a new one.")
        url = "https://naciscdn.org/naturalearth/110m/cultural/ne_110m_admin_0_countries.zip" # Get the natural earth world map
        get_file(url)

def read_carbon():
    countries_carbon = {}
    yearly_carbon = {}
    df = pd.read_excel(co2_cache, sheet_name="TOTALS BY COUNTRY")

    begin = True
    for line in df.to_numpy():
        if begin and line[0] != "IPCC_annex":
            continue
        elif begin:
            begin = False
            continue

        country = line[3]
        emissions = list(map(float, line[6:]))
        emissions = np.array(emissions)
        emissions = emissions * 0.001 # Convert Gigagrams into Megatonnes
        emissions = emissions.tolist()

        if country == "Serbia and Montenegro":
            if "Serbia" in countries_carbon and "Montenegro" in countries_carbon:
                countries_carbon["Serbia"].extend(emissions)
                yearly_carbon["Serbia"].append(sum(emissions))

                countries_carbon["Montenegro"].extend(emissions)
                yearly_carbon["Montenegro"].append(sum(emissions))
            else:
                countries_carbon["Serbia"] = emissions.copy()
                yearly_carbon["Serbia"] = [sum(emissions)]

                countries_carbon["Montenegro"] = emissions.copy()
                yearly_carbon["Montenegro"] = [sum(emissions)]
            continue # Skips adding the country the other way

        if country in countries_carbon:
            countries_carbon[country].extend(emissions)
            yearly_carbon[country].append(sum(emissions))
        else:
            countries_carbon[country] = emissions
            yearly_carbon[country] = [sum(emissions)]

    countries_carbon = dict(sorted(countries_carbon.items())) # Sort
    yearly_carbon = dict(sorted(yearly_carbon.items())) # Sort

    for country in countries_carbon:
        vals = countries_carbon[country]
        countries_carbon[country] = float(sum(vals)/len(vals))
    
    return countries_carbon, yearly_carbon

def read_temp():
    countries_temp = {}
    with open(temp_cache, "r") as f:
        reader = csv.reader(f)
        next(reader)

        current_country = ""
        current_year = []
        for line in reader:
            country = line[0].split(" (")[0]
            country_code = line[1]
            date = line[2].split("-")
            year = int(date[0])
            temp = float(line[-1])

            if current_country != country and year < 1970:
                continue
            elif current_country != country and year >= 1970:
                current_country = country
            elif year > 2025 or not country_code:
                continue

            current_year.append(temp)

            if len(current_year) == 12:
                average = sum(current_year)/len(current_year)
                if country in countries_temp:
                    countries_temp[country].append(average)
                else:
                    countries_temp[country] = [average]

                current_year.clear()

    countries_temp = dict(sorted(countries_temp.items())) # Sort

    countries_temp_diff = {}
    for country in countries_temp:
        temps = countries_temp[country]
        countries_temp_diff[country] = np.diff(temps)

    average_temps = {}
    for country in countries_temp:
        vals = countries_temp[country]
        average_temps[country] = float(sum(vals)/len(vals))
    
    return countries_temp, countries_temp_diff, average_temps

def draw_heatmap(data:dict, title:str, label:str, units:str, logarithmic:bool=False) -> figure:
    aliases = { # The data has different country names to the map
    "Russian Federation": "Russia",
    "United States": "United States of America",
    "Czech Republic": "Czechia",
    "Viet Nam": "Vietnam",
    "Korea, Republic of": "South Korea",
    "Korea, Democratic People's Republic of": "North Korea",
    "Taiwan_Province of China": "Taiwan",
    "Iran, Islamic Republic of": "Iran",
    "Macedonia, the former Yugoslav Republic of": "North Macedonia",
    "Syrian Arab Republic": "Syria",
    "Libyan Arab Jamahiriya": "Libya",
    "Moldova, Republic of": "Moldova",
    "Tanzania_United Republic of": "Tanzania",
    "Congo_the Democratic Republic of the": "Dem. Rep. Congo",
    "Lao People's Democratic Republic": "Laos",
    "Democratic Republic of Congo": "Dem. Rep. Congo",
    "Cote d'Ivoire": "Côte d'Ivoire",
    "Central African Republic": "Central African Rep.",
    "Bosnia and Herzegovina": "Bosnia and Herz.",
    "South Sudan": "S. Sudan",
    "East Timor": "Timor-Leste",
    "Eswatini": "eSwatini",
    "Equatorial Guinea": "Eq. Guinea",
    "Dominican Republic": "Dominican Rep.",
    "Western Sahara": "W. Sahara"
    }

    new_data = {}
    for country, value in data.items(): # Apply aliases to dataset
        if country in aliases:
            country = aliases[country]
        new_data[country] = value
    data = new_data

    world_map = gpd.read_file(map_cache)[["NAME", "geometry"]]

    country_pos = pd.DataFrame({"NAME": data.keys(), "value": data.values()})
    world_map = world_map.merge(country_pos, on="NAME", how="left") # Connect the map with the countries, to map the CO2 emissions
    glyph = GeoJSONDataSource(geojson=world_map.to_json())

    fig = figure(title=title, width=900, height=600, tooltips=[("Country", "@NAME"), (f"Value {units}", "@value")])

    fig.xaxis.visible = False
    fig.yaxis.visible = False
    fig.grid.visible = False
    fig.x_range.range_padding = 0
    fig.y_range.range_padding = 0

    palette = list(reversed(colors)) # Make higher value darker red color
    if logarithmic:
        mapper = LogColorMapper(palette=palette, low=min(data.values()), 
                                high=max(data.values()), nan_color="#708090") # Use logarithmic, since countries have a lot bigger than smaller
        key = ColorBar(color_mapper=mapper, ticker=LogTicker(), title=label)
    else:
        mapper = LinearColorMapper(palette=palette, low=min(data.values()), 
                                    high=max(data.values()), nan_color="#708090")
        key = ColorBar(color_mapper=mapper, title=label)
        
    fig.patches(
    "xs", "ys", source=glyph,
    fill_color={"field": "value", "transform": mapper}, # This makes the color map based on the value
    line_color="white", line_width=0.5,
    )

    fig.add_layout(key, "below")

    return fig

def scatter(carbon:list, temp:list) -> figure:
    if len(carbon) < 1 or len(temp) < 1 or len(carbon) != len(temp):
        raise ValueError("Data must be provided for scatter plot function.")

    fig = figure(title="CO2 Emission data vs. Temperature data")
    fig.xaxis.axis_label = "Yearly CO2 Emissions (Mt)"
    fig.yaxis.axis_label = "Yearly 2m Temperature (°C)"
    fig.x_range.range_padding = 0.05
    fig.y_range.range_padding = 0.05

    fig.scatter(carbon, temp, 20, marker="dot", color="red")

    x = np.array(carbon)
    y = np.array(temp)
    slope, intercept = np.polyfit(x, y, 1) # Make a regression line
    liney = slope * x + intercept # Make a list of points on the line

    r = round(np.corrcoef(x, y)[0][1], 4)

    fig.line(x, liney, color="blue", line_width=3, line_alpha=0.5, legend_label=f"Regression Line r = {r}")
    fig.legend.click_policy = "hide"
    fig.legend.location = "top_right"

    return fig, (slope, intercept)

def line_graph(data:list, title:str, ylabel:str) -> figure:
    fig = figure(title=title)
    fig.xaxis.axis_label = "Year"
    fig.yaxis.axis_label = ylabel
    fig.x_range.range_padding = 0
    fig.y_range.range_padding = 0.01

    x = np.array(range(1970, 2026))
    fig.line(x, data, color="red", line_width=2, line_alpha=1)

    slope, intercept = np.polyfit(x, data, 1) # Make a regression line
    liney = slope * x + intercept # Make a list of points on the line
    r = round(np.corrcoef(x, data)[0][1], 4)

    fig.line(x, liney, color="blue", line_width=3, line_alpha=0.5, legend_label=f"Regression Line r = {r}")
    fig.legend.click_policy = "hide"
    fig.legend.location = "top_left"
    return fig

get_caches() # Download the needed data

average_monthly_carbon, yearly_carbon = read_carbon()
average_yearly_carbon = {}
for country, value in yearly_carbon.items():
    average_yearly_carbon[country] = np.mean(value)

carbon_map = draw_heatmap(average_yearly_carbon, "World CO2 Emissions Heatmap", "Average Annual CO2 Emissions Key (logarithmic) (Mt)", "(Mt)", logarithmic=True)

yearly_temps, _, average_temps  = read_temp()
temp_map = draw_heatmap(average_temps, "World Temperature Heatmap", "Average Annual Temperature Key (°C)", "(°C)")

co2_data = []
tmp_data = []
for i in range(len(list(yearly_carbon.values())[0])):
    tmp_data.append([])

for country in yearly_carbon:
    for idx, val in enumerate(yearly_carbon[country]):
        tmp_data[idx].append(val)
for val in tmp_data:
    co2_data.append(sum(val)) # Global co2 emissions yearly


temperature_data = []
tmp_data = []
for i in range(len(list(yearly_temps.values())[0])):
    tmp_data.append([])

for country in yearly_temps:
    for idx, val in enumerate(yearly_temps[country]):
        tmp_data[idx].append(val)
for val in tmp_data:
    temperature_data.append(sum(val)/len(val))

scatter_plot, line = scatter(co2_data, temperature_data)

temp_line = line_graph(temperature_data, "Annual Average 2m Temperature", "Average 2m Temperature (°C)")
co2_line = line_graph(co2_data, "Annual Total CO2 Emissions", "Total CO2 Emissions (Mt)")

lines = row(co2_line, temp_line)
plot = column(lines, scatter_plot, carbon_map, temp_map)
show(plot)

predict_from = list(zip(range(1970, 2026), co2_data)) # Years + Yearly Average CO2 Data
co2_data = np.array(co2_data[:len(co2_data)-10]).reshape(-1, 1)

print(f"Regression Line: Slope: {line[0]}, Intercept: {line[1]}")

diffs = []
for idx, (year, co2) in enumerate(predict_from):
    prediction = line[0]*co2 + line[1]
    diffs.append(temperature_data[idx] - prediction)
    print(f"{year}: {prediction}; Real Temp: {temperature_data[idx]}; Diff: {diffs[-1]}")
diffs = np.mean(diffs)
print(f"Average deviation: {diffs}") # average deviation
