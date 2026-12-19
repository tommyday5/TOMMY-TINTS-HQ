"""Private HQ cash recovery scenarios from the labelled workbook cash floor."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING
from zoneinfo import ZoneInfo
from datetime import datetime
import time

RANGES = ("'Monthly Cost Review'!A67:B67", "'Monthly Cost Review'!A74:B75",
          "'Cash Engine'!A4:H5")
HOURS = (60, 80, 100)


def _money(value):
    try:
        n = Decimal(str(value))
    except InvalidOperation:
        raise ValueError('Invalid workbook amount.')
    if not n.is_finite() or n < 0 or n > 100000000:
        raise ValueError('Invalid workbook amount.')
    return n


def _cell(row, column):
    return row[column] if isinstance(row, list) and len(row) > column else None


def cash_hours_snapshot(payload, today):
    groups = payload.get('valueRanges', [])
    if len(groups) != 3:
        raise ValueError('Cash planning workbook not available.')
    out, minimum, cash = [group.get('values', []) for group in groups]
    if len(out) != 1 or len(minimum) != 2 or not cash:
        raise ValueError('Cash planning workbook is missing required figures.')
    for row, label in ((out[0], 'Observed 90-day business cash out before pay'),
                       (minimum[0], 'Personal cash minimum / month'),
                       (minimum[1], 'Minimum collected cash / month'),
                       (cash[0], 'Latest Bank Date')):
        if _cell(row, 0) != label:
            raise ValueError('The workbook layout changed. Check the finance source before using these figures.')
    business, personal, total = [_money(_cell(row, 1)) for row in (out[0], minimum[0], minimum[1])]
    if total <= 0 or abs(total-business-personal) > Decimal('.01'):
        raise ValueError('The workbook cash floor does not reconcile.')
    raw = _cell(cash[0], 1)
    try:
        as_of = (date(1899,12,30) + timedelta(days=int(raw)) if type(raw) in (int,float)
                 else date.fromisoformat(raw))
    except (ValueError, TypeError, OverflowError):
        raise ValueError('The last bank date could not be verified.')
    horizon = (today-as_of).days
    current_flag = _cell(cash[0], 7)
    if horizon < 0 or horizon > 7 or current_flag != 'CURRENT':
        raise ValueError('The bank feed is not current enough to show these hourly scenarios.')
    unreviewed = _cell(cash[1], 7) if len(cash)>1 else None
    if type(unreviewed) is not int or unreviewed < 0:
        unreviewed = None
    return dict(as_of=as_of.strftime('%d/%m/%Y'), total=total, business=business,
                personal=personal, unreviewed=unreviewed,
                scenarios=[(hours, (total/Decimal(hours)).quantize(Decimal('.01'), rounding=ROUND_CEILING))
                           for hours in HOURS])


def load_cash_hours(app):
    import requests
    from hq_sheets_live import SPREADSHEET_ID
    provider = app.extensions['hq_sheets_connection']()
    if not provider or provider[1] <= time.time():
        raise ValueError('Connect Google Sheets in HQ to load the cash figures.')
    response = requests.get('https://sheets.googleapis.com/v4/spreadsheets/'+SPREADSHEET_ID+'/values:batchGet',
        headers={'Authorization':'Bearer '+provider[0]},
        params=[('valueRenderOption','UNFORMATTED_VALUE'),('dateTimeRenderOption','SERIAL_NUMBER')]+[
            ('ranges', value) for value in RANGES], timeout=6)
    response.raise_for_status()
    return cash_hours_snapshot(response.json(), datetime.now(ZoneInfo('Europe/London')).date())
