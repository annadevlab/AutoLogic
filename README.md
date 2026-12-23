# AutoLogic v0.1 (funny way of saying its not done)

The purpose of this awful concoction of python files is to turn the TIA Portal Function Block Diagram PDFs into the DS 40-05 Asset Control Spreadsheet tabs, including in its entirety. There may be a future where this more accurately uses the Openness API and such, but I don't fully understand that side yet. This entire thing is limited by my two week knowledge of doing this.

This is a draft README. The art of doing this is not my forte but if I think about it hard enough, I'm sure it will be. It still needs to be a lot more detailed.

## Setup
1. Python 3.14 (from python.org - remember to tick "Add python.exe to PATH" when installing).
2. Open a terminal in the AutoLogic folder

       pip install -r requirements.txt

If it doesn't work, and you freshly changed versions,, try this: py -3.14 -m pip install -r requirements.txt

## Running it
    python autologic.py

It asks what you want to do (one job per run), then lets you pick the files by number.

Put the input/s into the input folder.

OPTIONS (outputs will shockingly be in the folder named output):
1. Create sub-module
2. Create function block
3. Create (what we're calling rudimentarily as) the yellow tab
4. Combine for the full thing (yellow tabs, grey tabs)
5. Double check a sub-module/function block
6. Double check a yellow tab

## Folders
input, output, resources (was gonna put BANK there but I don't need it anymore)

## The Python files
- `autologic.py` - menu start here
- `understandpdf.py` - reads tia pdf
- `logic.py` - grey tab (with help from below)
- `logic_grid.py` - make column/row grid
- `logic_titles.py` - network titles (spelling, capitalisation, wrap around text)
- `logic_simplify.py` - tidy logic before draw
- `logic_blocks.py` - shared layout pieces
- `logic_layout.py` - lays out and draws each network
- `logic_fb.py` - sub module call boxes 
- `logic_shapes.py` - the excel shapes
- `bigblock.py` - makes the yellow tabs
- `add_tagsuffix.py` - puts tag suffixes into the grey call boxes
- `combine.py` - joins tabs into one workbook without breaking shapes like normally does
- `doublecheck.py` - checks grey and yellow tabs against the PDFs

## Tag suffixes (yellow tabs)
`tag_suffixes.json` lists, for each pin name, its P, M1, M2 and a short description. AutoLogic counts
x itself. Pins missing from the file get a blank suffix and are listed on the Debug sheet - add them
to the JSON and run option 3 again. Start from `resources/tag_suffixes_example.json`.
