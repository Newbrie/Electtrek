
import geopandas as gpd
import tkinter as tk
from tkinter import filedialog

def inspect_gpkg():

    # Open file selection window
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)

    gpkg_file = filedialog.askopenfilename(
        title="Select a GeoPackage file",
        filetypes=[
            ("GeoPackage files", "*.gpkg"),
            ("All files", "*.*")
        ]
    )

    root.destroy()

    if not gpkg_file:
        print("No file selected.")
        return

    print("\nSelected file:", gpkg_file)

    try:
        # List all layers
        layers = gpd.list_layers(gpkg_file)

        print("\nLayers found:")
        print(layers["name"].to_list())

        # Inspect each layer
        for layer_name in layers["name"]:

            print("\n" + "=" * 80)
            print(f"LAYER: {layer_name}")
            print("=" * 80)

            # Read ONLY the first 10 records
            gdf = gpd.read_file(
                gpkg_file,
                layer=layer_name,
                rows=10
            )

            print(f"Records displayed: {len(gdf)}")
            print(f"CRS: {gdf.crs}")

            print("\nCOLUMN NAMES:")
            print("-" * 80)

            for column in gdf.columns:
                print(column)

            print("\nFIRST 10 RECORDS - ALL COLUMN VALUES")
            print("-" * 80)

            print(gdf.to_string(index=False))

    except Exception as e:
        print("\nERROR:", e)


if __name__ == "__main__":
    inspect_gpkg()
