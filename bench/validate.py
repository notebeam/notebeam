"""Every bar of every sheet must add up: each hand's notes and rests fill the bar exactly."""
import re, sys
def check(xml):
    errs = []
    m = re.search(r"<beats>(\d+)</beats><beat-type>(\d+)</beat-type>", xml)
    num, den = int(m.group(1)), int(m.group(2)); div = int(re.search(r"<divisions>(\d+)", xml).group(1))
    full = num * div * 4 // den
    for mm in re.finditer(r'<measure number="(\d+)"( implicit="yes")?>(.*?)</measure>', xml, re.S):
        body = mm.group(3)
        parts = body.split("<backup>")
        lens = []
        for part in parts:
            tot = 0
            for n in re.findall(r"<note>(.*?)</note>", part, re.S):
                if "<chord/>" in n: continue
                tot += int(re.search(r"<duration>(\d+)", n).group(1))
            if "<backup>" in body and part is not parts[0]:
                pass
            lens.append(tot)
        exp = full
        if mm.group(2):
            exp = lens[0]
        for L in lens:
            if L != exp: errs.append((mm.group(1), lens, exp))
        for n in re.findall(r"<note>(.*?)</note>", body, re.S):
            if "<type>" not in n and 'measure="yes"' not in n: errs.append((mm.group(1), "no type"))
    return errs
if __name__ == "__main__":
    import glob
    bad = 0
    for f in sys.argv[1:]:
        e = check(open(f).read())
        if e: bad += 1; print(f, e[:3])
    print("checked", len(sys.argv) - 1, "bad", bad)
