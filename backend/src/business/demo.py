from random import Random


def demo_rows():
    rng = Random(421129)
    points = []
    recipes = [
        ("PH-R03", (357, 112), (358, 110), (360, 111)),
        ("PH-R07", (68, 212), (144, 305), (66, 213)),
        ("PH-R11", (176, 288), (175, 284), (177, 290)),
    ]
    for frame, reference, recheck_a, recheck_b in recipes:
        for split, tag, centers, count in [
            ("参考", "R1", reference, 40), ("参考", "R2", reference, 40),
            ("复验", "V1", recheck_a, 25), ("复验", "V2", recheck_b, 25),
        ]:
            batch = f"{frame}-{tag}"
            for index in range(count):
                center = centers[0] if index < count * 0.72 else centers[1]
                phase = round((center + rng.gauss(0, 3.4)) % 360, 3) % 360
                points.append({
                    "sample_id": f"{batch}-{index + 1:02}", "frame": frame, "batch": batch,
                    "split": split, "phase_deg": phase,
                })
    return points


def _pair_batch(rng, frame, from_gen, to_gen, batch, role, count, offset_deg, centers, pair_noise=0.15):
    """生成一批同一测次双机读数；现用 = 旧 + offset + 微小双机差噪声。"""
    rows = []
    for index in range(count):
        center = centers[index % len(centers)]
        old = round((center + rng.gauss(0, 3.0)) % 360, 3)
        current = round((old + offset_deg + rng.gauss(0, pair_noise)) % 360, 3) % 360
        rows.append({
            "measure_id": f"{batch}-{index + 1:03d}",
            "frame": frame,
            "from_generation": from_gen,
            "to_generation": to_gen,
            "batch": batch,
            "role": role,
            "old_phase_deg": old,
            "current_phase_deg": current,
            "note": "",
        })
    return rows


def comparison_demo_rows():
    """跨代双机对照演示数据。

    - PH-R12：拟合批与整批校验批一致，偏移 12.5°，误差均远小于 1° → 可跨代接用；
    - PH-R13：拟合路径 15°，校验整批路径 18°，分歧与校验误差都超过 1° → 不可用；
    - PH-R14：不提供任何对照记录 → 旧代批次无可用换算。
    """
    rng = Random(20261201)
    rows = []
    rows += _pair_batch(rng, "PH-R12", "E1", "E2", "PH-R12-CAL-F1", "拟合", 24, 12.5, (210, 305))
    rows += _pair_batch(rng, "PH-R12", "E1", "E2", "PH-R12-CAL-C1", "校验", 24, 12.5, (212, 303), pair_noise=0.2)
    rows += _pair_batch(rng, "PH-R13", "E1", "E2", "PH-R13-CAL-F1", "拟合", 24, 15.0, (70, 210))
    rows += _pair_batch(rng, "PH-R13", "E1", "E2", "PH-R13-CAL-C1", "校验", 24, 18.0, (72, 208), pair_noise=0.12)
    return rows


def legacy_rows():
    """旧编码器代次 E1 的复验批演示数据（相位先落在现用零位坐标，再折回旧代读数）。"""
    rng = Random(20261202)
    points = []
    # frame: (现用坐标的参考中心, 复验V1中心, 复验V2中心, 旧代→现用偏移)
    recipes = [
        ("PH-R12", (357, 112), (358, 110), (360, 111), 12.5),
        ("PH-R13", (68, 212), (68, 210), (70, 213), 15.0),
        ("PH-R14", (176, 288), (175, 284), (177, 290), 0.0),
    ]
    for frame, reference, recheck_a, recheck_b, offset in recipes:
        for split, tag, centers, count in [
            ("参考", "R1", reference, 40), ("参考", "R2", reference, 40),
            ("复验", "V1", recheck_a, 25), ("复验", "V2", recheck_b, 25),
        ]:
            batch = f"{frame}-E1-{tag}"
            for index in range(count):
                center = centers[0] if index < count * 0.72 else centers[1]
                current_phase = round((center + rng.gauss(0, 3.4)) % 360, 3) % 360
                # 旧代读数 = 现用读数 - 该代偏移（换算方向：现用 = 旧 + offset）。
                legacy_phase = round((current_phase - offset) % 360, 3) % 360
                points.append({
                    "sample_id": f"{batch}-{index + 1:02}",
                    "frame": frame,
                    "batch": batch,
                    "split": split,
                    "phase_deg": legacy_phase,
                    "encoder_generation": "E1",
                })
    return points
