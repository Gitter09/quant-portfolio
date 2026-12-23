from io import BytesIO
from statistics import median
from zipfile import BadZipFile, ZipFile
from xml.etree.ElementTree import ParseError

from .inputs import Failure, number


def workbook(sheet_name, fill):
    import xlsxwriter

    output = BytesIO()
    with xlsxwriter.Workbook(output, {'in_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False}) as book:
        sheet = book.add_worksheet(sheet_name)
        sheet.set_column('A:A', 26)
        sheet.set_column('B:F', 18)
        fill(book, sheet)
    output.seek(0)
    return output


def write_comps_sheet(book, unit, target, peers):
    sheet = book.add_worksheet('Comps & Valuation')
    sheet.set_column('A:A', 31)
    sheet.set_column('B:G', 19)
    header = book.add_format({'bold': True, 'bg_color': '#1f2937', 'font_color': 'white'})
    amounts = book.add_format({'num_format': '#,##0.00'})
    multiples = book.add_format({'num_format': '0.00"x"'})
    sheet.write_string('A1', f"Comparable Company Analysis - {target['ticker']}")
    sheet.write_string('A2', f'Figures in {unit} (absolute units)')
    sheet.write_row('A4', ['Ticker', 'Price', 'Market Cap', 'Net Debt', 'LTM EBITDA',
                           'Enterprise Value', 'EV/EBITDA'], header)

    def company(row, item, label):
        sheet.write_string(row - 1, 0, label)
        sheet.write_row(row - 1, 1, [item[key] for key in ('price', 'market_cap', 'net_debt', 'ebitda')], amounts)
        ev = item['ev']
        sheet.write_formula(f'F{row}', f'=IF(COUNT(C{row}:D{row})<2,"",C{row}+D{row})',
                            amounts, ev if ev is not None else '')
        sheet.write_formula(f'G{row}', f'=IF(OR(E{row}<=0,F{row}=""),"",F{row}/E{row})',
                            multiples, ev / item['ebitda'] if ev is not None else '')

    for row, peer in enumerate(peers, 5):
        company(row, peer, peer['ticker'])
    target_row = len(peers) + 6
    company(target_row, target, target['ticker'] + ' (Target)')
    median_row = target_row + 5
    peer_median = median(peer['ev'] / peer['ebitda'] for peer in peers)
    ev = target['ebitda'] * peer_median
    sheet.write_string(f'A{median_row - 1}', 'Implied Valuation', header)
    for row, (label, formula, style, value) in enumerate([
            ('Peer Group Median', f'=MEDIAN(G5:G{target_row-2})', multiples, peer_median),
            ('Implied Enterprise Value', f'=E{target_row}*B{median_row}', amounts, ev),
            ('Implied Equity Value', f'=B{median_row+1}-D{target_row}', amounts, ev - target['net_debt']),
    ], median_row):
        sheet.write_string(f'A{row}', label)
        sheet.write_formula(f'B{row}', formula, style, value)
    return target_row, median_row


def lbo_workbook(result, unit, comps=None):
    a = result['assumptions']
    sens = result['sensitivity']
    legacy = result['mode'] == 'comps'

    def fill(book, sheet):
        for i, row in enumerate([('Currency', unit), ('Entry EBITDA', a['target_ebitda']),
                                 ('Exit EBITDA', a['exit_ebitda']), ('Total debt paydown', a['debt_paydown']),
                                 ('IRR (percentage points)', a['lbo_irr']), ('Hold years', a['lbo_years']),
                                 ('Entry leverage', a['lbo_leverage']), ('Exit multiple input', a['lbo_exit_mult']),
                                 ('FCF conversion (%)', a['lbo_fcf'] if legacy else None),
                                 ('Peer median', a['peer_median'] if legacy else None)]):
            sheet.write_row(i, 0, row)
        if legacy:
            sheet.write_formula('B3', '=B2', None, a['exit_ebitda'])
            sheet.write_formula('B4', '=B2*B9/100*B6', None, a['debt_paydown'])
        if comps:
            target_row, median_row = write_comps_sheet(book, unit, *comps)
            sheet.write_formula('B2', f"='Comps & Valuation'!E{target_row}", None, a['target_ebitda'])
            sheet.write_formula('B10', f"='Comps & Valuation'!B{median_row}", None, a['peer_median'])
        effective = 'IF(B8=0,B10,B8)' if legacy else 'B8'
        rows = [('Entry debt', '=B2*B7', result['entry_debt']),
                ('Exit debt', '=MAX(0,B11-B4)', result['exit_debt']),
                ('Sponsor equity', f'=IF(B3*{effective}<B12,NA(),(B3*{effective}-B12)/(1+B5/100)^B6)', result['sponsor_equity']),
                ('Enterprise value', '=B11+B13', result['ev']), ('Entry multiple', '=B14/B2', result['entry_multiple']),
                ('Exit enterprise value', f'=B3*{effective}', result['exit_ev'])]
        for i, (label, formula, value) in enumerate(rows, 10):
            sheet.write_string(i, 0, label)
            sheet.write_formula(i, 1, formula, None, value)
        sheet.write_string('A17', 'Leverage / Exit multiple')
        for j, mul in enumerate(sens['exit_multiples']):
            sheet.write_formula(16, j+1, f'={effective}{(j-2) * (1 if legacy else .5):+g}', None, mul)
        for i, lev in enumerate(sens['leverage']):
            row = i + 18
            sheet.write_formula(row-1, 0, f'=B7{(i-2)*.5:+g}', None, lev)
            for j, value in enumerate(sens['matrix'][i]):
                x = f'{chr(66+j)}$17'
                debt = f'$B$2*$A{row}'
                remaining = f'MAX(0,{debt}-$B$4)'
                formula = f'=IF(OR($A{row}<0,{x}<=0,$B$3*{x}<{remaining}),"",{debt}+($B$3*{x}-{remaining})/(1+$B$5/100)^$B$6)'
                sheet.write_formula(row-1, j+1, formula, None, value if value is not None else '')

    return workbook('Reverse LBO', fill)


def dcf_workbook(result):
    a = result['assumptions']
    sensitivity = result['sensitivity']['matrix_grid']
    multiple = a['method'] == 'multiple'

    def fill(book, sheet):
        percent = book.add_format({'num_format': '0.00%'})
        money = book.add_format({'num_format': f'"{a["currency"]} "#,##0.00'})
        for i, key in enumerate(('currency', 'ticker', 'method', 'fcf', 'shares', 'net_debt', 'ebitda',
                                 'growth_rate', 'discount_rate', 'terminal_rate', 'current_price')):
            style = (percent if key in ('growth_rate', 'discount_rate') or
                     (key == 'terminal_rate' and a['method'] == 'growth') else
                     money if key in ('fcf', 'net_debt', 'ebitda', 'current_price') else None)
            sheet.write(i, 0, key.replace('_', ' ').title())
            if key in ('currency', 'ticker', 'method'):
                sheet.write_string(i, 1, a[key])
            else:
                sheet.write_number(i, 1, a[key], style)
        sheet.write_row('A18', ['Year', 'FCF', 'PV of FCF', 'EBITDA'])
        for yr in range(1, 6):
            row = 18 + yr
            sheet.write_number(row - 1, 0, yr)
            fcf = a['fcf'] * (1 + a['growth_rate']) ** yr
            sheet.write_formula(f'B{row}', f'=$B$4*(1+$B$8)^A{row}', money, fcf)
            sheet.write_formula(f'C{row}', f'=B{row}/(1+$B$9)^A{row}', money, fcf/(1+a['discount_rate'])**yr)
            sheet.write_formula(f'D{row}', f'=$B$7*(1+$B$8)^A{row}', money, a['ebitda']*(1+a['growth_rate'])**yr)
        for i, (name, formula, value) in enumerate([
                ('PV of projected FCF', '=SUM(C19:C23)', result['pv_fcf']),
                ('PV of terminal value', '=IF(B3="multiple",D23*B10,B23*(1+B10)/(B9-B10))/(1+B9)^A23', result['pv_terminal']),
                ('Enterprise value', '=B12+B13', result['enterprise_value']),
                ('Value per share', '=(B14-B6)/B5', result['intrinsic_value'])], 11):
            sheet.write_string(i, 0, name)
            sheet.write_formula(i, 1, formula, money, value)
        sheet.write_string('A16', 'Upside vs. current price')
        upside = result['upside']
        sheet.write_formula('B16', '=IF(B11>0,B15/B11-1,"")', percent, upside / 100 if upside is not None else '')

        sheet.write_string('A25', 'Terminal / Discount rate')
        term_format = book.add_format({'num_format': '0.00"x"'}) if multiple else percent
        for col in range(5):
            offset = (col - 2) * .005
            sheet.write_formula(24, col + 1, f'=$B$9{offset:+g}', percent, a['discount_rate'] + offset)
        step = 1 if multiple else .0025
        for row, scenarios in enumerate(sensitivity, 26):
            offset = row - 28
            term = f'$A{row}'
            sheet.write_formula(f'A{row}', f'=$B$10{offset:+d}*IF($B$3="multiple",1,0.0025)',
                                term_format, a['terminal_rate'] + offset * step)
            for col, value in enumerate(scenarios):
                rate = f'{chr(66 + col)}$25'
                invalid = f'IF($B$3="multiple",{term}<=0,OR({term}<=-1,{term}>={rate}))'
                terminal = f'IF($B$3="multiple",$D$23*{term},$B$23*(1+{term})/({rate}-{term}))'
                formula = (f'=IF(OR({rate}<=0,{invalid}),"",'
                           f'(NPV({rate},$B$19:$B$23)+{terminal}/(1+{rate})^$A$23-$B$6)/$B$5)')
                sheet.write_formula(row - 1, col + 1, formula, money, value if value is not None else '')

    return workbook('DCF', fill)


def sample():
    def fill(_, sheet):
        sheet.write_column('A1', ['LTM EBITDA', 'Total Debt', 'Cash'])
        sheet.write_column('B1', [100, 40, 10])
    return workbook('Databook', fill)


BOOK_LABELS = ({'EBITDA', 'ADJUSTED EBITDA', 'OPERATING EBITDA', 'LTM EBITDA'},
               {'TOTAL DEBT', 'GROSS DEBT', 'TOTAL BORROWINGS'},
               {'CASH', 'CASH & EQUIVALENTS', 'CASH AND CASH EQUIVALENTS'})


def databook(upload, scale):
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    if not upload.filename or not upload.filename.lower().endswith('.xlsx'):
        raise Failure('Upload an XLSX workbook', 'databook')
    stream = upload.stream
    try:
        with ZipFile(stream) as archive:
            entries = archive.infolist()
            if len(entries) > 128 or sum(item.file_size for item in entries) > 20 * 1024 * 1024:
                raise Failure('Expanded workbook is too large', 'databook', 413)
            if ('[Content_Types].xml' not in archive.namelist() or any(item.flag_bits & 1 or
                    item.filename.lower().endswith('vbaproject.bin') for item in entries)):
                raise Failure('Invalid XLSX workbook', 'databook')
        stream.seek(0)
        book = load_workbook(stream, read_only=True, data_only=False, keep_links=False)
        try:
            values = {}
            for label, val in book.worksheets[0].iter_rows(min_col=1, max_col=2, max_row=10000, values_only=True):
                if not isinstance(label, str):
                    continue
                label = label.upper().strip()
                for i, aliases in enumerate(BOOK_LABELS):
                    if label in aliases:
                        if i in values or not isinstance(val, (int, float)) or isinstance(val, bool):
                            raise Failure('Use one numeric value per required row', 'databook')
                        values[i] = number({'databook': val}, 'databook', low=1e-9 if i == 0 else 0)
            if len(values) != 3:
                raise Failure('Expected EBITDA, total debt and cash in columns A and B', 'databook')
        finally:
            book.close()
        ebitda, debt, cash = (values[i] * scale for i in range(3))
        return dict(ebitda=ebitda, total_debt=debt, cash=cash, net_debt=debt-cash)
    except (BadZipFile, InvalidFileException, IndexError, KeyError, OSError, ParseError, TypeError, ValueError) as exc:
        raise Failure('Invalid XLSX workbook', 'databook') from exc
