"""Observed HAProxy service state per completed UTC minute."""
from io import BytesIO
from datetime import datetime, timezone
import time

from sqlalchemy import select, func

from ..orm import AvailabilityRow, ClusterNodeRow


async def report(db, hours, goal):
    end = int(time.time() // 60)
    first = end - hours * 60
    rows = (await db.execute(select(AvailabilityRow.node_id, AvailabilityRow.running, func.count())
        .where(AvailabilityRow.minute >= first, AvailabilityRow.minute < end)
        .group_by(AvailabilityRow.node_id, AvailabilityRow.running))).all()
    counts = {(nid, up): n for nid, up, n in rows}
    results = []
    for node in await db.scalars(select(ClusterNodeRow).order_by(ClusterNodeRow.name)):
        enrolled = int(node.enrolled_at.replace(tzinfo=timezone.utc).timestamp() // 60)
        total = max(0, end - max(first, enrolled))
        up, down = counts.get((node.id, True), 0), counts.get((node.id, False), 0)
        observed = up + down
        missing = max(0, total - observed)
        rate = up * 100 / observed if observed else None
        verdict = "unknown" if not observed else "partial" if missing else "met" if rate >= goal else "missed"
        results.append(dict(id=node.id, name=node.name, address=node.address, up=up, down=down,
                            missing=missing, availability=rate, verdict=verdict))
    return dict(start=first * 60, end=end * 60, hours=hours, goal=goal, rows=results)


def export(data, kind, lang):
    tr = lang == "tr"
    title = "HAProxy Guard  /  " + ("Hizmet sürekliliği" if tr else "Service availability")
    end = datetime.fromtimestamp(data["end"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    info = f'{end}   |   {data["hours"]} h   |   SLA {data["goal"]}%'
    note = ("Süreler dakika cinsindendir. Ölçümsüz dakikalar orana dahil edilmez. Eksik veride SLA sonucu verilmez."
            if tr else "Minutes without a reading are excluded from availability. Incomplete periods have no SLA verdict.")
    headers = (["Sunucu", "Adres", "Aktif dk", "Kapalı dk", "Ölçümsüz dk", "Aktif %", "SLA"] if tr else
               ["Server", "Address", "Up min", "Down min", "Unknown min", "Uptime %", "SLA"])
    labels = dict(zip(["met","missed","partial","unknown"], ["Sağlandı","Altında","Eksik","Veri yok"]
                     if tr else ["Met","Missed","Partial","No data"]))
    rows = [[r["name"], r["address"], r["up"], r["down"], r["missing"],
             r["availability"], labels[r["verdict"]]] for r in data["rows"]]
    buf = BytesIO()
    if kind == "xlsx":
        import xlsxwriter
        book = xlsxwriter.Workbook(buf, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False})
        sheet = book.add_worksheet("SLA")
        heading = book.add_format({"bold": True, "bg_color": "#17334D", "font_color": "#FFFFFF"})
        number = book.add_format({"num_format": "0.0000"})
        for col, width in enumerate([34, 28, 16, 16, 18, 16, 16]):
            sheet.set_column(col, col, width)
        for idx, value in enumerate([title, info, note]):
            sheet.merge_range(idx, 0, idx, 6, value, heading if idx == 0 else None)
        sheet.write_row(4, 0, headers, heading)
        for i, row in enumerate(rows, 5):
            sheet.write_row(i, 0, row)
            if row[5] is not None:
                sheet.write_number(i, 5, row[5], number)
        sheet.freeze_panes(5, 2)
        sheet.autofilter(4, 0, 4+len(rows), 6)
        book.close()
    else:
        import cairocffi as cairo
        surface = cairo.PDFSurface(buf, 842, 595)
        context = cairo.Context(surface)
        context.select_font_face("DejaVu Sans")

        def text(value, x, y, size=10, maximum=770, white=False):
            context.set_font_size(size)
            context.set_source_rgb(*((1, 1, 1) if white else (0.09, 0.16, 0.23)))
            value = " ".join(str(value).split())[:256]
            if context.text_extents(value)[4] > maximum:
                while context.text_extents(value + "...")[4] > maximum:
                    value = value[:-1]
                value += "..."
            context.move_to(x, y)
            context.show_text(value)

        def line(values, y, header=False):
            context.set_source_rgb(*((0.09, 0.2, 0.3) if header else (0.93, 0.95, 0.97)))
            context.rectangle(30, y-15, 780, 22)
            context.fill()
            x = 38
            for item, width in zip(values, [187, 150, 80, 80, 98, 90, 95]):
                value = "-" if item is None else f"{item:.4f}" if isinstance(item, float) else item
                text(value, x, y, maximum=width-16, white=header)
                x += width

        for offset in range(0, max(1, len(rows)), 17):
            text(title, 30, 45, 19)
            text(info, 30, 69, 11)
            line(headers, 103, True)
            for index, row in enumerate(rows[offset:offset+17]):
                line(row, 129 + index*24)
            text(note, 30, 560, maximum=716)
            text(offset//17+1, 786, 560)
            context.show_page()
        surface.finish()
    return buf.getvalue()
