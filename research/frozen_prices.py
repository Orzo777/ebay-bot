"""Ціни жовтня 2026 — ЛИШЕ для тестів (RAM_PRICES_OFF=1): тести перевіряють логіку, а не ринок.
17.12.2026: новий замір продажів більше не змінює очікувані вердикти. Живі ціни — ram_alert.REAL_BASE / SEG_PRICES і console_alert."""
REAL_BASE = {
    ("ddr5", "udimm", False, 32, 2): dict(p25=328, med=372, st=19, period=30, name="DDR5 UDIMM 32 ГБ (2×16) кіт"),
    ("ddr5", "udimm", False, 64, 2): dict(p25=617, med=688, st=9, period=30, name="DDR5 UDIMM 64 ГБ (2×32) кіт"),
    ("ddr5", "udimm", False, 16, 1): dict(p25=146, med=165, st=6, period=14, name="DDR5 UDIMM 16 ГБ (одна планка)"),
    ("ddr5", "udimm", False, 32, 1): dict(p25=229, med=285, st=15, period=30, name="DDR5 UDIMM 32 ГБ (одна планка)"),
    ("ddr5", "sodimm", False, 32, 2): dict(p25=258, med=294, st=8, period=14, name="DDR5 SO-DIMM 32 ГБ (2×16) кіт"),
    ("ddr5", "sodimm", False, 64, 2): dict(p25=529, med=611, st=10, period=30, name="DDR5 SO-DIMM 64 ГБ (2×32) кіт"),
    ("ddr5", "sodimm", False, 32, 1): dict(p25=258, med=277, st=16, period=30, name="DDR5 SO-DIMM 32 ГБ"),
    ("ddr5", "sodimm", False, 16, 1): dict(p25=129, med=153, st=18, period=30, name="DDR5 SO-DIMM 16 ГБ"),
    # 31.10 (користувач: «ноутбучна пам'ять — такий самий напрям, як ПК, розширити й вирівняти»): реальні продажі eBay.de
    # (вживані, сторінка «Verkauft», 1 489 назв, класифікатор бота): 2×8 — 105 продажів за ~80 дн., 2×48 — 24 за ~57 дн.
    # Раніше обидва — «цей тип не купуємо»; на KA 31.10 пропустили «Samsung 2×8 DDR5 SO-DIMM» за 49 €.
    ("ddr5", "sodimm", False, 16, 2): dict(p25=106, med=126, st=38, period=30, name="DDR5 SO-DIMM 16 ГБ (2×8) кіт"),
    ("ddr5", "sodimm", False, 96, 2): dict(p25=863, med=1042, st=12, period=30, name="DDR5 SO-DIMM 96 ГБ (2×48) кіт"),
    ("ddr5", "udimm", False, 48, 2): dict(p25=462, med=474, st=9, period=30, name="DDR5 UDIMM 48 ГБ (2×24) кіт"),
    ("ddr5", "udimm", False, 16, 2): dict(p25=193, med=209, st=10, period=30, name="DDR5 UDIMM 16 ГБ (2×8) кіт"),
    ("ddr5", "udimm", False, 64, 4): dict(p25=614, med=661, st=3, period=30, name="DDR5 UDIMM 64 ГБ (4×16) кіт"),
    ("ddr4", "sodimm", False, 32, 2): dict(p25=106, med=124, st=15, period=30, name="DDR4 SO-DIMM 32 ГБ (2×16) кіт"),
    ("ddr4", "udimm", False, 32, 2): dict(p25=143, med=169, st=30, period=30, name="DDR4 UDIMM 32 ГБ (2×16) кіт"),
    ("ddr4", "udimm", False, 64, 2): dict(p25=300, med=357, st=6, period=30, name="DDR4 UDIMM 64 ГБ (2×32) кіт"),
    # 4 планки — свій ринок, а не «дві пари»: 4×16 DDR4 продається за 260 €, а як дві пари бот рахував ~338 € (завищено)
    ("ddr4", "udimm", False, 64, 4): dict(p25=214, med=260, st=6, period=30, name="DDR4 UDIMM 64 ГБ (4×16) кіт"),
    ("ddr4", "sodimm", False, 32, 1): dict(p25=137, med=161, st=15, period=14, name="DDR4 SO-DIMM 32 ГБ"),
    ("ddr4", "sodimm", False, 64, 2): dict(p25=244, med=276, st=5, period=30, name="DDR4 SO-DIMM 64 ГБ (2×32) кіт"),
}
SEG_PRICES = {
    ("ddr5", "udimm", False, 32, 2): {"brand": (350, 383), "oem": (256, 283), "brand_fast": (361, 393), "brand_slow": (311, 326),
                                      "oem_slow": (256, 280)},
    ("ddr5", "udimm", False, 64, 2): {"brand": (622, 696), "oem": (480, 511), "brand_fast": (687, 723), "brand_slow": (517, 614)},
    ("ddr5", "udimm", False, 16, 2): {"brand": (200, 219), "oem": (169, 179), "brand_fast": (219, 236), "brand_slow": (193, 209)},
    ("ddr5", "udimm", False, 64, 4): {"brand": (661, 666)},
    ("ddr5", "sodimm", False, 32, 2): {"oem": (258, 293)},
    ("ddr4", "udimm", False, 32, 2): {"brand": (157, 178), "oem": (98, 109), "brand_fast": (158, 179), "brand_slow": (122, 174),
                                      "oem_fast": (98, 110), "oem_slow": (99, 108)},
    ("ddr4", "udimm", False, 64, 2): {"brand": (314, 370), "oem": (230, 289), "brand_fast": (336, 377), "oem_fast": (233, 289),
                                      "oem_slow": (230, 260)},
    ("ddr4", "udimm", False, 64, 4): {"brand": (256, 284), "oem": (171, 185), "brand_fast": (278, 317), "brand_slow": (214, 232)},
    ("ddr4", "sodimm", False, 32, 1): {"oem_fast": (141, 161), "oem_slow": (108, 119)},
    ("ddr4", "sodimm", False, 32, 2): {"brand": (118, 143), "oem": (103, 121), "oem_fast": (102, 122), "oem_slow": (103, 110)},
    ("ddr4", "sodimm", False, 64, 2): {"oem": (238, 276), "oem_fast": (253, 299)},
}
CONSOLES = {"XBOX_SERIES_X": (538, 571), "PS5_DISC": (450, 475), "PS5_DIGITAL": (414, 444), "SWITCH2": (381, 403)}
