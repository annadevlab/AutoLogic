"""autologic.py - AutoLogic v0.1, the program you run.

    python autologic.py

It asks what you want to do, lets you pick the files (from the input and output folders) by
number, and saves the result in the output folder.  One job per run.

    1  Create sub-module (grey tab)        logic.py      + doublecheck.py
    2  Create function block (grey tab)    logic.py      + doublecheck.py
    3  Create yellow tabs                  bigblock.py   + doublecheck.py
    4  Combine into the full DS 40-05      combine.py    (+ add_tagsuffix.py)
    5  Double-check a grey tab             doublecheck.py
    6  Double-check yellow tabs            doublecheck.py
"""
# os = files and folders, sys = Python's settings, tempfile = scratch files, warnings = Python's warning messages
import os, sys, tempfile, warnings
warnings.filterwarnings('ignore')            # openpyxl warns about drawings it cannot read - harmless

# the folder this file is in (the AutoLogic folder)
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)                     # so the other AutoLogic files can be imported

# shown at the top of the menu
VERSION = 'v0.1'
# the input folder
INPUT = os.path.join(HERE, 'input')
# the output folder
OUTPUT = os.path.join(HERE, 'output')
# the resources folder
RESOURCES = os.path.join(HERE, 'resources')
# the baseline workbook (General Symbols, base sheets, code tables)
BASELINE = os.path.join(RESOURCES, 'BASELINE_DS40-05.xlsx')
# the coil / latch shapes
SHAPES = os.path.join(RESOURCES, 'shapes')

# shown before any yellow-tab option
YELLOW_WARNING = ('Warning: the creator has limited knowledge of the yellow tabs, so this will '
                  'probably be half complete and bad.')


# =====================================================================================
#  SMALL HELPERS FOR ASKING QUESTIONS
# =====================================================================================
def ask(question):
    """Ask a question and return the typed answer (spaces trimmed)."""
    # input() waits for the user to type something and press Enter
    return input(question).strip()


def files_like(extensions, folders=None):
    """All files in the input and output folders (or the folders given) ending in one of the extensions."""
    # the files found
    found = []
    # each folder
    for folder in (folders or (INPUT, OUTPUT)):
        # (only if it exists)
        if os.path.isdir(folder):
            # each file in it, in name order
            for f in sorted(os.listdir(folder)):
                # the right kind of file, and not Excel's temporary "~$" lock file
                if f.lower().endswith(extensions) and not f.startswith('~$'):   # ~$ = Excel's lock files
                    # add its full path
                    found.append(os.path.join(folder, f))
    # all the files found
    return found


def show_list(paths):
    """Print a numbered list of files, showing which folder each one is in."""
    # number them from 1
    for i, p in enumerate(paths, 1):
        # the folder's name (input or output)
        folder = os.path.basename(os.path.dirname(p))
        # e.g. "  3. two.pdf   (input)"
        print(f'   {i:>2}. {os.path.basename(p)}   ({folder})')


def pick_one(what, extensions, allow_none=False, folders=None):
    """Let the user pick one file by number.  Returns its path (or None if allowed and chosen)."""
    # the files to choose from
    paths = files_like(extensions, folders)
    # none:
    if not paths:
        # stop with a message
        raise SystemExit(f'No {"/".join(extensions)} files found in the input or output folder.')
    # the question
    print(f'\nWhich file is the {what}?')
    # "none" allowed:
    if allow_none:
        # show 0 as "none"
        print('    0. (none)')
    # the numbered list
    show_list(paths)
    # keep asking until the answer is valid
    while True:
        # read the answer
        a = ask('Number: ')
        # 0 = none
        if allow_none and a == '0':
            return None
        # a number in the list:
        if a.isdigit() and 1 <= int(a) <= len(paths):
            # that file
            return paths[int(a) - 1]
        # anything else: ask again
        print('   Please type one of the numbers above.')


def pick_many(what, extensions):
    """Let the user pick several files by number, e.g. '3, 1, 4'.  The order typed is kept."""
    # the files to choose from
    paths = files_like(extensions)
    # none:
    if not paths:
        # stop with a message
        raise SystemExit(f'No {"/".join(extensions)} files found in the input or output folder.')
    # the question
    print(f'\nWhich files are the {what}?  Type the numbers separated by commas, in the order you want.')
    # the numbered list
    show_list(paths)
    # keep asking until the answer is valid
    while True:
        # split "3, 1, 4" into ["3", "1", "4"]
        parts = [p.strip() for p in ask('Numbers: ').split(',') if p.strip()]
        # every one is a number in the list:
        if parts and all(p.isdigit() and 1 <= int(p) <= len(paths) for p in parts):
            # those files, in the order typed
            return [paths[int(p) - 1] for p in parts]
        # otherwise ask again
        print('   Please type numbers from the list, separated by commas.')


def pick_sheet(xlsx):
    """Let the user pick one tab of a workbook by number."""
    # openpyxl reads Excel files
    import openpyxl
    # the workbook's tab names
    names = openpyxl.load_workbook(xlsx, read_only=True).sheetnames
    # the question
    print('\nWhich tab?')
    # the numbered list
    for i, n in enumerate(names, 1):
        print(f'   {i:>2}. {n}')
    # keep asking until the answer is valid
    while True:
        # read the answer
        a = ask('Number: ')
        # a number in the list:
        if a.isdigit() and 1 <= int(a) <= len(names):
            # that tab
            return names[int(a) - 1]
        # otherwise ask again
        print('   Please type one of the numbers above.')


def out_path(filename):
    """Full path of a file in the output folder (the folder is made if it is missing)."""
    # make the output folder if needed
    os.makedirs(OUTPUT, exist_ok=True)
    # the full path
    return os.path.join(OUTPUT, filename)


def check_writable(path):
    """Stop with a clear message if the output file is open in Excel (Windows locks it)."""
    # the file already exists:
    if os.path.exists(path):
        # try opening it for writing (without changing it)
        try:
            open(path, 'a').close()
        # Windows says no -> it is open in Excel
        except PermissionError:
            # stop with a clear message
            raise SystemExit(f'{os.path.basename(path)} is open in Excel - close it and run again.')


def findings_sheet(rows, headings, title):
    """A small workbook with one sheet of findings, saved to a temporary file.  Returns its path."""
    # openpyxl writes Excel files
    import openpyxl
    # bold and grey fill for the headings
    from openpyxl.styles import Font, PatternFill
    # a new workbook
    wb = openpyxl.Workbook()
    # its one sheet
    ws = wb.active
    # named as asked
    ws.title = title
    # the headings
    ws.append(headings)
    # make them bold on grey
    for c in ws[1]:
        c.font = Font(bold=True)
        c.fill = PatternFill('solid', fgColor='D9D9D9')
    # one row per finding
    for r in rows:
        ws.append(list(r))
    # column widths
    for col, width in zip('ABCDEF', (52, 12, 90, 60, 20, 20)):
        ws.column_dimensions[col].width = width
    # headings stay visible when scrolling
    ws.freeze_panes = 'A2'
    # a scratch file
    path = tempfile.mktemp(suffix='.xlsx')
    # save it there
    wb.save(path)
    # hand back where it is
    return path


def grey_check_rows(results):
    """Turn doublecheck.compare() results into rows: (network, sheet row, finding)."""
    # the rows
    rows = []
    # each network's result
    for tia, drawn, issues in results:
        # its number and title (or the tab's title if TIA doesn't have it)
        name = f"N{tia['number']} {tia['title']}" if tia else f"(sheet) {drawn['title']}"
        # its row on the tab
        row = drawn['row'] if drawn else ''
        # no issues:
        if not issues:
            # one "OK" row
            rows.append((name, row, 'OK'))
        # issues:
        for text in issues:
            # one row per issue
            rows.append((name, row, text))
    # all the rows
    return rows


# =====================================================================================
#  THE SIX JOBS
# =====================================================================================
def create_grey(kind):
    """Options 1 and 2: make a grey logic tab from a TIA PDF, then double-check it."""
    # the grey-tab maker, the grid, the combiner and the checker
    import logic, logic_grid, combine, doublecheck
    # tells whether a block is a sub-module call
    from logic_simplify import is_fb_call
    # choose the PDF
    pdf = pick_one('TIA printout (PDF) of the block', ('.pdf',))
    # column widths from SUB_MODULE_BASE / FUNCTION_BLOCK_BASE
    logic_grid.load_base_widths(BASELINE)            # column widths from SUB_MODULE_BASE / FUNCTION_BLOCK_BASE
    print('\nReading the PDF and drawing the tab - this can take a minute...')
    # a scratch file for the new tab
    tmp = tempfile.mktemp(suffix='.xlsx')
    # make the tab
    model, report, S = logic.build(pdf, tmp, SHAPES)
    # openpyxl reads Excel files
    import openpyxl
    # the new tab's name
    sheet = openpyxl.load_workbook(tmp, read_only=True).sheetnames[0]
    # does the block call sub-modules?
    has_calls = any(is_fb_call(b) for n in model['networks'] if not n.get('_skip') for b in n['blocks'])
    # picked sub-module but it calls sub-modules:
    if kind == 'sub' and has_calls:
        # say so
        print('NOTE: this block calls sub-modules, so it was laid out as a FUNCTION BLOCK.')
    # picked function block but it calls none:
    if kind == 'fb' and not has_calls:
        # say so
        print('NOTE: this block calls no sub-modules, so it was laid out as a SUB-MODULE.')
    # ---- the double-check: read the new tab back and compare it with the PDF
    # ---- the double-check: read the new tab back and compare it with the PDF
    # compare
    results = doublecheck.compare(pdf, tmp, sheet)
    # networks with issues
    bad = [r for r in results if r[2]]
    # a small workbook with the results
    check = findings_sheet(grey_check_rows(results), ['Network', 'Sheet row', 'Finding'], 'DoubleCheck')
    # ---- one file: the tab, its Debug sheet and the DoubleCheck sheet
    # ---- one file: the tab, its Debug sheet and the DoubleCheck sheet
    # the output file, named after the tab
    out = out_path(sheet + '.xlsx')
    # make sure it isn't open in Excel
    check_writable(out)
    # a new workbook using the baseline's colours
    o = combine.Out(BASELINE)
    # the grey tab
    o.add_sheet(tmp, sheet)
    # its Debug sheet
    o.add_sheet(tmp, 'Debug')
    # the DoubleCheck sheet
    o.add_sheet(check, 'DoubleCheck')
    # save it
    o.save(out)
    # print a summary
    print(f"\n{model['block'].get('name')}: {len(model['networks'])} networks, {len(S.dr.items)} shapes")
    # each network the maker was unsure about...
    for num, title, warns in report:
        if warns:
            # ...print it
            print(f'  CHECK N{num} {title}: ' + '; '.join(dict.fromkeys(warns)))
    # the double-check result
    print(f'Double-check: {len(results) - len(bad)}/{len(results)} networks match the TIA logic')
    # each network with issues...
    for tia, drawn, issues in bad:
        # ...print them
        print(f"  N{tia['number'] if tia else '?'}: " + '; '.join(issues))
    # where the file was saved
    print(f'\nSaved: {out}')


def create_yellow():
    """Option 3: make the yellow tabs, then double-check them."""
    # the yellow-tab maker, the checker, openpyxl
    import bigblock, doublecheck, openpyxl
    # show the warning
    print('\n' + YELLOW_WARNING)
    # ask whether to carry on
    if ask('Carry on? (y/n): ').lower() not in ('y', 'yes'):
        # no -> stop
        return
    # choose OB1
    ob1 = pick_one('OB1 printout (PDF)', ('.pdf',))
    # choose the block printouts
    fbs = pick_many('printouts (PDF) of the blocks that need a yellow tab', ('.pdf',))
    # choose the suffix list (from input, output or resources)
    js = pick_one('tag suffix list (JSON)', ('.json',), folders=(INPUT, OUTPUT, RESOURCES))
    # the block names
    blocks = [bigblock.block_name_of(f, bigblock.ob1_calls(ob1)) for f in fbs]
    # the file name: Yellow_ + first block (+ how many more)
    name = 'Yellow_' + blocks[0] + (f'_and_{len(blocks) - 1}_more' if len(blocks) > 1 else '')
    # in the output folder
    out = out_path(name + '.xlsx')
    # make sure it isn't open in Excel
    check_writable(out)
    print('\nMaking the yellow tabs...')
    # make the yellow tabs
    report = bigblock.build(out, BASELINE, ob1, fbs, js)
    # double-check them
    findings = doublecheck.check_yellow(out, ob1, fbs, BASELINE)
    # open the result
    wb = openpyxl.load_workbook(out)
    # suffix list + double-check results
    bigblock.add_debug_sheet(wb, report, findings)        # suffix list + double-check results
    # save
    wb.save(out)
    # store the suffix answers next to the formulas again (saving drops them)
    bigblock.cache_values(out, report)
    # for each block...
    for block, rep in report.items():
        # ...the pins with no suffix
        blank = [x['name'] for x in rep['rows'] if not x['suffix']]
        # ...print a summary
        print(f"  {block}: {len(rep['rows'])} pins" + (f", {len(blank)} without a suffix: {blank}" if blank else ''))
    # findings that matter
    problems = [f for f in findings if f[2] in ('ERROR', 'WARN')]
    # print how many
    print(f'Double-check: {len(problems)} finding(s) - see the Debug sheet')
    # where the file was saved
    print(f'\nSaved: {out}')


def combine_everything():
    """Option 4: General Symbols + yellow tabs + grey tabs in one DS 40-05 workbook."""
    # the combiner, openpyxl
    import combine, openpyxl
    # the name for the file
    name = ask('\nName of the thing (goes after "DS 40- 05 Asset Control Spreadsheet - "): ')
    # choose the yellow workbook (or none)
    yellow = pick_one('workbook with the yellow tabs', ('.xlsx',), allow_none=True)
    # choose the grey workbooks
    greys = pick_many('workbooks with the grey tabs', ('.xlsx',))
    # (workbook, tab) pairs
    grey_tabs = []
    # each grey workbook
    for g in greys:
        # a file made by AutoLogic has one grey tab (+ Debug / DoubleCheck); otherwise ask which tabs
        # its tabs, without Debug / DoubleCheck
        tabs = [t for t in openpyxl.load_workbook(g, read_only=True).sheetnames if t not in ('Debug', 'DoubleCheck')]
        # only one: take it
        if len(tabs) == 1:
            grey_tabs.append((g, tabs[0]))
        # several:
        else:
            # ask which ones
            print(f'\n{os.path.basename(g)} has several tabs - which are grey tabs to include?')
            # numbered list
            for i, t in enumerate(tabs, 1):
                print(f'   {i:>2}. {t}')
            # keep asking until the answer is valid
            while True:
                # split "3, 1, 4"
                parts = [p.strip() for p in ask('Numbers (comma separated, in order): ').split(',') if p.strip()]
                # all valid numbers:
                if parts and all(p.isdigit() and 1 <= int(p) <= len(tabs) for p in parts):
                    # done
                    break
                # otherwise ask again
                print('   Please type numbers from the list.')
            # add the chosen tabs, in the order typed
            grey_tabs += [(g, tabs[int(p) - 1]) for p in parts]
    # the output file name
    out = out_path(f'DS 40- 05 Asset Control Spreadsheet - {name}.xlsx')
    # make sure it isn't open in Excel
    check_writable(out)
    print('\nCombining...')
    # build the full workbook
    tabs, filled = combine.combine_all(out, BASELINE, yellow, grey_tabs)
    # for each grey tab...
    for sheet, cells in filled.items():
        # ...that got call-box suffixes:
        if cells:
            # ...say how many
            print(f'  {sheet}: {len(cells)} call-box suffixes filled in')
    # list the tabs
    print('Tabs: ' + ', '.join(tabs))
    # where the file was saved
    print(f'\nSaved: {out}')


def check_grey():
    """Option 5: compare any grey tab with its TIA PDF and save the findings."""
    # the checker
    import doublecheck
    # choose the PDF
    pdf = pick_one('TIA printout (PDF) of the block', ('.pdf',))
    # choose the workbook
    xlsx = pick_one('workbook with the grey tab', ('.xlsx',))
    # choose the tab
    sheet = pick_sheet(xlsx)
    print('\nChecking...')
    # compare
    results = doublecheck.compare(pdf, xlsx, sheet)
    # turn the results into rows
    rows = grey_check_rows(results)
    # networks with issues
    bad = [r for r in results if r[2]]
    # the output file
    out = out_path(f'DoubleCheck_{sheet}.xlsx')
    # make sure it isn't open in Excel
    check_writable(out)
    # shutil moves files
    import shutil
    # save the results there
    shutil.move(findings_sheet(rows, ['Network', 'Sheet row', 'Finding'], 'DoubleCheck'), out)
    # print a summary
    print(f'{len(bad)} of {len(results)} networks need a look')
    # where the file was saved
    print(f'\nSaved: {out}')


def check_yellow():
    """Option 6: check yellow tabs against the PDFs and save the findings."""
    # the checker, shutil moves files
    import doublecheck, shutil
    # show the warning
    print('\n' + YELLOW_WARNING)
    # choose the yellow workbook
    xlsx = pick_one('workbook with the yellow tabs', ('.xlsx',))
    # choose OB1
    ob1 = pick_one('OB1 printout (PDF)', ('.pdf',))
    # choose the block printouts
    fbs = pick_many('printouts (PDF) of the blocks on those yellow tabs', ('.pdf',))
    # check them
    findings = doublecheck.check_yellow(xlsx, ob1, fbs, BASELINE)
    # the output file
    out = out_path('DoubleCheck_Yellow.xlsx')
    # make sure it isn't open in Excel
    check_writable(out)
    # save the findings there
    shutil.move(findings_sheet(findings, ['Tab', 'Pin', 'Severity', 'Finding'], 'DoubleCheck'), out)
    # findings that matter
    problems = [f for f in findings if f[2] in ('ERROR', 'WARN')]
    # print how many
    print(f'{len(problems)} finding(s)')
    # where the file was saved
    print(f'\nSaved: {out}')


# =====================================================================================
#  THE MENU
# =====================================================================================
# the menu: (text shown, job to run) - "lambda" wraps a job with its setting
MENU = [
    ('Create sub-module (grey tab)', lambda: create_grey('sub')),
    ('Create function block (grey tab, has sub-modules inside)', lambda: create_grey('fb')),
    ('Create yellow tabs  (work in progress)', create_yellow),
    ('Combine yellow + grey tabs into the full DS 40-05', combine_everything),
    ('Double-check a grey tab', check_grey),
    ('Double-check yellow tabs  (work in progress)', check_yellow),
]


def main():
    """Show the menu, ask for a number, run that job."""
    # the title
    print(f'\nAutoLogic {VERSION}')
    # a line under it
    print('=' * 40)
    # the baseline is needed for everything
    if not os.path.exists(BASELINE):
        # stop if it is missing
        raise SystemExit(f'Missing {BASELINE} - it is needed for every option.')
    # show the options, numbered
    for i, (label, _) in enumerate(MENU, 1):
        print(f'  {i}. {label}')
    # keep asking until the answer is valid
    while True:
        # read the answer
        a = ask('\nWhat would you like to do? (1-6): ')
        # 1 to 6:
        if a.isdigit() and 1 <= int(a) <= len(MENU):
            # done
            break
        # otherwise ask again
        print('   Please type a number from 1 to 6.')
    # run the chosen job
    MENU[int(a) - 1][1]()


# start the program when this file is run
if __name__ == '__main__':
    main()
