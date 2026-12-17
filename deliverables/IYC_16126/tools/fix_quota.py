"""Copy the IYC quota.xls with Q10a's main sample and boost set up as the questionnaire asks.

Usage: python tools/fix_quota.py IYC_16126_quota.xls IYC_16126_quota_fixed.xls

Q10a and the team's quota tab: Main N=1,200, If You Care buyer boost N=300 after Main
fills, N=1,500 in all. The generated Sample sheet held all three with Main unlimited.
Decipher counts a sheet once per respondent, so the boost and the total get sheets of
their own (fix_iyc.py step 21 calls them after the Main gate):
- Sample: Category_Consumers 1200 (overquota jumps to the Q10a_FULL gate).
- Boost: If_You_Care_Boost 300; Main_Full_Other 0, which ends a non-buyer as over quota.
- Total: qual 1500.
Every other sheet is copied as it is.
"""
import sys
import xlrd
import xlwt

source, target = sys.argv[1], sys.argv[2]
book = xlrd.open_workbook(source)
out = xlwt.Workbook()
NEW = {
    "Sample": [["# = Sample and If You Care Buyer Quotas"], ["Category_Consumers", 1200]],
    "Boost": [["# = If You Care Buyer Boost"], ["If_You_Care_Boost", 300], ["Main_Full_Other", 0]],
    "Total": [["# = Total"], ["qual", 1500]],
}
for sheet in book.sheets():
    copy = out.add_sheet(sheet.name)
    rows = [sheet.row_values(r) for r in range(sheet.nrows)]
    if sheet.name == "defines":
        rows = [
            [v[0], "hasMarker('iyc_boost')", v[2]] if v[0] == "If_You_Care_Boost" else v for v in rows
        ]
        rows.append(["Main_Full_Other", "hasMarker('main_full') and not hasMarker('iyc_boost')", "Main full, not an If You Care buyer"])
    rows = NEW.get(sheet.name, rows)
    for r, values in enumerate(rows):
        for c, value in enumerate(values):
            if value != "":
                copy.write(r, c, value)
    if sheet.name == "Sample":
        for name in ("Boost", "Total"):
            extra = out.add_sheet(name)
            for r, values in enumerate(NEW[name]):
                for c, value in enumerate(values):
                    extra.write(r, c, value)
out.save(target)
print("Sample: Main 1200; Boost: boost 300, other 0; Total: 1500")
