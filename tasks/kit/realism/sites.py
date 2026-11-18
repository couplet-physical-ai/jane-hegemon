"""Site profiles for kit realism level 2 (D55): what the room around a task's station is made of and what is in it.

Each profile is written from what that kind of real workroom looks like (US commercial and light-industrial
interiors): the floor, the walls, the ceiling and its fixtures, the shelving along the walls and what stands on it, and
the notices on the wall. A task names its profile in task.json `realism.site`; the builder (tasks.kit.realism) places
everything by the same rules for every task. Nothing here was chosen from a canary result.

Notice text is what such rooms have on their walls (safety, hygiene, house rules, a schedule); it never names a task, a
seed, a test or anything a visitor would not see on a real wall, and it is Veil-linted at build time.
"""
from __future__ import annotations

# floor / wall / ceiling: material classes (tasks.kit.realism.CLASSES); colour: linear-ish sRGB hex of the paint / finish
# ceiling: None = open to the roof as the setting has it (daylight settings); height: ceiling height (m)
# fixture: troffer (2x4 lensed LED in a tile grid), panel (2x2 flat LED), batten (surface LED strip), highbay (round),
#          vapour (sealed LED batten), none
# shelving: steel (grey powder-coated boltless), wire (chrome wire), timber (plywood shelves on uprights), rack (speed rack)
# products: the kinds tasks.kit.realism.products draws (carton, tote, book, pot, case, instrument, sack, jar, binder, tray)
SITES: dict[str, dict] = {
    "greenhouse": {
        "floor": "concrete", "floor_color": "#8a877f", "wall": None, "ceiling": None, "height": 3.2, "fixture": "batten",
        "shelving": "timber", "products": ["pot", "pot", "tray", "sack", "pot"],
        "notices": [("BIOSECURITY", ["Clean boots in the footbath", "before entering the houses", "Report pests to the grower"]),
                    ("IRRIGATION", ["Zone 2  Mon Wed Fri  06:00", "Zone 3  daily  06:30", "Hand-water seedlings only"])],
        "wall_color": "#d9d6cc",
    },
    "cold_room": {
        "floor": "quarry", "floor_color": "#9c8f80", "wall": "panel", "wall_color": "#e6e7e3", "ceiling": "panel",
        "ceiling_color": "#e3e4e0", "height": 2.6, "fixture": "vapour", "shelving": "wire",
        "products": ["sample_box", "sample_box", "tote", "jar", "sample_box"],
        "notices": [("COLD ROOM 2 - 4 C", ["Keep the door closed", "Log every sample in and out", "Alarm: call facilities x4410"]),
                    ("SAMPLE STORAGE", ["Shelf A  incoming", "Shelf B  in test", "Shelf C  hold / release"])],
    },
    "library_back": {
        "floor": "tile_floor", "floor_color": "#c9c6bd", "wall": "block", "wall_color": "#dcd8cc", "ceiling": "ceiling_tile",
        "ceiling_color": "#e9e8e2", "height": 2.75, "fixture": "troffer", "shelving": "steel",
        "products": ["book", "book", "book", "binder", "tote"],
        "notices": [("RETURNS ROOM", ["Staff only", "Check in every item before shelving", "Holds go to the holds shelf"]),
                    ("DAMAGED ITEMS", ["Wet or torn items: set aside", "in the mending tray with a slip"])],
    },
    "pottery": {
        "floor": "concrete", "floor_color": "#9a958b", "wall": "block", "wall_color": "#d8d4c8", "ceiling": "deck",
        "ceiling_color": "#c9c9c4", "height": 3.4, "fixture": "batten", "shelving": "timber",
        "products": ["greenware", "greenware", "sack", "bucket", "greenware"],
        "notices": [("STUDIO RULES", ["Wet-clean only - no sweeping", "Label every piece with your name", "Reclaim bucket by the sink"]),
                    ("KILN SCHEDULE", ["Bisque  Tue / Fri", "Glaze  Wed", "Load sign-up on the board"])],
    },
    "pharmacy": {
        "floor": "tile_floor", "floor_color": "#cfccc4", "wall": "painted_wall", "wall_color": "#e4e1d8",
        "ceiling": "ceiling_tile", "ceiling_color": "#ecebe6", "height": 2.75, "fixture": "troffer", "shelving": "steel",
        "products": ["carton_small", "carton_small", "tote", "carton_small", "binder"],
        "notices": [("DISPENSING AREA", ["Authorized staff only", "Second check before bagging", "Will-call: file by last name"]),
                    ("TEMPERATURE LOG", ["Fridge 2-8 C  check twice daily", "Initial and time every entry"])],
    },
    "bike_shop": {
        "floor": "concrete", "floor_color": "#7f7c76", "wall": "block", "wall_color": "#d2cfc6", "ceiling": "deck",
        "ceiling_color": "#bdbdb8", "height": 3.3, "fixture": "batten", "shelving": "steel",
        "products": ["carton", "parts_bin", "carton", "tote", "carton"],
        "notices": [("SERVICE QUEUE", ["Tag every bike with its ticket", "Parts on the job tray, not the bench", "Torque to spec"]),
                    ("SHOP SAFETY", ["Eye protection at the grinder", "Wipe up oil right away"])],
    },
    "optician_lab": {
        "floor": "tile_floor", "floor_color": "#c3c2bd", "wall": "painted_wall", "wall_color": "#e1e0da",
        "ceiling": "ceiling_tile", "ceiling_color": "#ecebe6", "height": 2.75, "fixture": "troffer", "shelving": "steel",
        "products": ["job_tray", "carton_small", "job_tray", "binder", "carton_small"],
        "notices": [("FINISHING LAB", ["One job per tray", "Check axis before edging", "Coolant top-up Mondays"]),
                    ("ESD AREA", ["Wrist strap at the bench", "No food or drink"])],
    },
    "bakery": {
        "floor": "quarry", "floor_color": "#9d6f55", "wall": "block", "wall_color": "#e8e5dc", "ceiling": "ceiling_tile",
        "ceiling_color": "#ecebe6", "height": 2.9, "fixture": "troffer", "shelving": "wire",
        "products": ["pastry_box", "sack", "pastry_box", "tote", "sheet_pan"],
        "notices": [("WASH HANDS", ["Employees must wash hands", "before returning to work"]),
                    ("PICKUP ORDERS", ["Tie and label every box", "Shelf by pickup time", "Call the customer at 5 pm"])],
    },
    "battery_lab": {
        "floor": "epoxy", "floor_color": "#8e9294", "wall": "painted_wall", "wall_color": "#dfded8",
        "ceiling": "ceiling_tile", "ceiling_color": "#ecebe6", "height": 2.9, "fixture": "troffer", "shelving": "steel",
        "products": ["instrument", "carton_small", "instrument", "tote", "binder"],
        "notices": [("CELL TEST LAB", ["Cells in carriers only", "Check channel before loading", "Thermal event: evacuate, call x4400"]),
                    ("ESD PROTECTED AREA", ["Wrist strap required", "Grey mats grounded"])],
    },
    "rental_house": {
        "floor": "tile_floor", "floor_color": "#bfbdb6", "wall": "painted_wall", "wall_color": "#e0ded6",
        "ceiling": "ceiling_tile", "ceiling_color": "#ecebe6", "height": 2.8, "fixture": "troffer", "shelving": "steel",
        "products": ["case", "case", "carton", "case", "tote"],
        "notices": [("RETURNS DESK", ["Check every case against the slip", "Damage: photo and tag", "Batteries to the charging rack"]),
                    ("PREP SCHEDULE", ["Morning pickups ready by 08:30", "Afternoon returns checked by 17:00"])],
    },
    "workshop": {
        "floor": "concrete", "floor_color": "#85827b", "wall": "block", "wall_color": "#d4d1c7", "ceiling": "deck",
        "ceiling_color": "#c4c4bf", "height": 3.3, "fixture": "batten", "shelving": "steel",
        "products": ["carton", "parts_bin", "tote", "carton", "parts_bin"],
        "notices": [("SHOP RULES", ["Safety glasses at all times", "Clean your station at end of shift"]),
                    ("WORK IN PROGRESS", ["Tag every job", "Finished jobs to the out shelf"])],
    },
}


def profile(name: str) -> dict:
    if name not in SITES:
        raise SystemExit(f"realism.site {name!r}: one of {sorted(SITES)}")
    return SITES[name]
