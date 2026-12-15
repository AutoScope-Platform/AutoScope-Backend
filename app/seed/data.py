"""The demo world: people, places, listings and garages, as plain data tables.

Everything here is fictional: names, businesses, phone numbers, plates and VINs are made up
(VINs are generated with a valid check digit so they look and validate like real ones).
Business names are invented; any resemblance to a real company is accidental.

Prices are naira (converted to kobo when written). Coordinates are (latitude, longitude)
of real neighbourhoods so distance search and the maps look right.

`build.py` turns these tables into rows; `stories.py` adds the activity (orders, bookings,
tows, insurance, chats, reviews) on top.
"""

from __future__ import annotations

from app.core.permissions import Role

# --- Places -------------------------------------------------------------------------------
# key: (street address, area, city, latitude, longitude)
PLACES: dict[str, tuple[str, str, str, float, float]] = {
    "lekki_admiralty": ("23 Admiralty Way", "Lekki Phase 1", "Lagos", 6.4478, 3.4723),
    "lekki_fola_osibo": ("14 Fola Osibo Road", "Lekki Phase 1", "Lagos", 6.4436, 3.4762),
    "vi_akin_adesola": ("41 Akin Adesola Street", "Victoria Island", "Lagos", 6.4312, 3.4214),
    "vi_ligali": ("27 Ligali Ayorinde Street", "Victoria Island", "Lagos", 6.4296, 3.4291),
    "vi_adeola_odeku": ("10 Adeola Odeku Street", "Victoria Island", "Lagos", 6.4298, 3.4203),
    "ikoyi_awolowo": ("90 Awolowo Road", "Ikoyi", "Lagos", 6.4499, 3.4349),
    "ikeja_oba_awolowo": ("112 Obafemi Awolowo Way", "Ikeja", "Lagos", 6.6015, 3.3492),
    "ikeja_allen": ("58 Allen Avenue", "Ikeja", "Lagos", 6.6009, 3.3531),
    "ikeja_gra": ("6 Isaac John Street", "Ikeja GRA", "Lagos", 6.5789, 3.3552),
    "ladipo": ("Ladipo Auto Spare Parts Market, Ladipo Street", "Mushin", "Lagos", 6.5455, 3.3492),
    "berger": ("3 Kara Road, Ojodu Berger", "Ojodu", "Lagos", 6.6398, 3.3679),
    "surulere": ("75 Adeniran Ogunsanya Street", "Surulere", "Lagos", 6.4921, 3.3569),
    "yaba": ("201 Herbert Macaulay Way", "Yaba", "Lagos", 6.5094, 3.3771),
    "ajah": ("Km 23 Lekki-Epe Expressway, by Addo Road", "Ajah", "Lagos", 6.4674, 3.5712),
    "apapa": ("18 Creek Road", "Apapa", "Lagos", 6.4486, 3.3593),
    "gbagada": ("5 Diya Street", "Gbagada", "Lagos", 6.5560, 3.3871),
    "magodo": ("12 CMD Road, Magodo", "Magodo", "Lagos", 6.6152, 3.3824),
    "maryland": ("Mobolaji Bank Anthony Way, Maryland", "Maryland", "Lagos", 6.5711, 3.3678),
    "third_mainland": (
        "Third Mainland Bridge, inbound Oworonshoki",
        "Lagos Island",
        "Lagos",
        6.5212,
        3.4005,
    ),
    "lekki_toll": ("Lekki Toll Plaza, Lekki-Epe Expressway", "Lekki", "Lagos", 6.4362, 3.4537),
    "sangotedo": ("Novare Mall roundabout, Sangotedo", "Ajah", "Lagos", 6.4747, 3.6280),
    "oshodi": ("Oshodi interchange, Agege Motor Road", "Oshodi", "Lagos", 6.5551, 3.3429),
    "abj_wuse2": ("15 Aminu Kano Crescent, Wuse 2", "Wuse", "Abuja", 9.0817, 7.4721),
    "abj_wuse_z4": ("Plot 1102 Herbert Macaulay Way, Wuse Zone 4", "Wuse", "Abuja", 9.0659, 7.4834),
    "abj_garki": ("22 Gimbiya Street, Area 11", "Garki", "Abuja", 9.0365, 7.4893),
    "abj_cbd": (
        "Plot 778 Independence Avenue, Central Business District",
        "Central Area",
        "Abuja",
        9.0559,
        7.4918,
    ),
    "ph_gra": ("9 Tombia Street, GRA Phase 2", "GRA", "Port Harcourt", 4.8203, 7.0031),
    "ph_trans_amadi": ("44 Trans-Amadi Road", "Trans-Amadi", "Port Harcourt", 4.8156, 7.0348),
}


def place(key: str) -> tuple[str, str, str, float, float]:
    return PLACES[key]


# --- VINs -----------------------------------------------------------------------------------
_TRANSLIT = dict(zip("ABCDEFGHJKLMNPRSTUVWXYZ", (1, 2, 3, 4, 5, 6, 7, 8, 1, 2, 3, 4, 5, 7, 9, 2, 3, 4, 5, 6, 7, 8, 9), strict=True))  # fmt: skip
_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
_YEAR = dict(zip(range(2010, 2027), "ABCDEFGHJKLMNPRST", strict=True))


def vin(prefix: str, year: int, plant: str, serial: int) -> str:
    """A 17-character VIN: 8-character maker/model prefix, check digit, model year, plant,
    serial. The check digit is computed the standard way, so decoders accept it."""
    raw = f"{prefix}0{_YEAR[year]}{plant}{serial:06d}"
    total = sum((int(c) if c.isdigit() else _TRANSLIT[c]) * w for c, w in zip(raw, _WEIGHTS, strict=True))  # fmt: skip
    check = "X" if total % 11 == 10 else str(total % 11)
    return raw[:8] + check + raw[9:]


# --- People ---------------------------------------------------------------------------------
# Every e-mail is @demo.ng or @autoscope.ng: those domains always get the mock sign-in code
# outside production, so demo logins keep working when real e-mail is switched on.
STAFF = [
    # key, full name, email, phone, role
    ("adaora", "Adaora Eze", "adaora@autoscope.ng", "+2348010000001", Role.ADMIN),
    ("support", "Tunde Bello", "support@autoscope.ng", "+2348010000002", Role.SUPPORT),
]

# key, full name, email, phone, home place
CUSTOMERS = [
    ("kunle", "Kunle Adeyemi", "kunle@demo.ng", "+2348020000001", "lekki_fola_osibo"),
    ("chioma", "Chioma Okafor", "chioma@demo.ng", "+2348020000002", "surulere"),
    ("emeka", "Emeka Nwosu", "emeka@demo.ng", "+2348020000003", "ikeja_gra"),
    ("aisha", "Aisha Bello", "aisha@demo.ng", "+2348020000004", "abj_wuse2"),
    ("tobi", "Tobi Ogunleye", "tobi@demo.ng", "+2348020000005", "ajah"),
    ("ifeoma", "Ifeoma Eze", "ifeoma@demo.ng", "+2348020000006", "ph_gra"),
    ("segun", "Segun Bakare", "segun@demo.ng", "+2348020000007", "magodo"),
    ("halima", "Halima Yusuf", "halima@demo.ng", "+2348020000008", "vi_adeola_odeku"),
]

# key, contact person, business name, email, phone, role, place, logo colour (hex)
BUSINESSES = [
    # Dealers
    ("lekki_autos", "Femi Johnson", "Lekki Autos", "lekki.autos@demo.ng", "+2348030000001", Role.DEALER, "lekki_admiralty", "#0B3D91"),
    ("ikeja_hub", "Bola Akinwale", "Ikeja Auto Hub", "ikeja.hub@demo.ng", "+2348030000002", Role.DEALER, "ikeja_oba_awolowo", "#B22222"),
    ("eko_prestige", "Daniel Okoro", "Eko Prestige Autos", "eko.prestige@demo.ng", "+2348030000003", Role.DEALER, "vi_akin_adesola", "#1F1F1F"),
    ("berger_mart", "Ibrahim Lawal", "Berger Car Mart", "berger.cars@demo.ng", "+2348030000004", Role.DEALER, "berger", "#E67E22"),
    ("zone4_autos", "Usman Garba", "Zone 4 Autos", "zone4.autos@demo.ng", "+2348030000005", Role.DEALER, "abj_wuse_z4", "#16A085"),
    ("rivers_gallery", "Tamuno Briggs", "Rivers Auto Gallery", "rivers.autos@demo.ng", "+2348030000006", Role.DEALER, "ph_trans_amadi", "#6C3483"),
    # Parts sellers
    ("ngozi_parts", "Ngozi Okonkwo", "Ngozi Auto Parts", "ngozi.parts@demo.ng", "+2348040000001", Role.PARTS_PROVIDER, "ladipo", "#C0392B"),
    ("chukwudi_spares", "Chukwudi Eze", "Chukwudi & Sons Spares", "ladipo.spares@demo.ng", "+2348040000002", Role.PARTS_PROVIDER, "ladipo", "#2E4053"),
    ("apapa_tyres", "Kayode Fashola", "Apapa Tyre & Battery Centre", "apapa.tyres@demo.ng", "+2348040000003", Role.PARTS_PROVIDER, "apapa", "#212F3D"),
    ("ikeja_genuine", "Funke Adebayo", "Ikeja Genuine Parts", "ikeja.genuine@demo.ng", "+2348040000004", Role.PARTS_PROVIDER, "ikeja_allen", "#1E8449"),
    ("garki_spares", "Musa Danjuma", "Garki Auto Spares", "garki.spares@demo.ng", "+2348040000005", Role.PARTS_PROVIDER, "abj_garki", "#7D6608"),
    # Mechanics
    ("ola_motors", "Ola Balogun", "Ola Motors", "ola.motors@demo.ng", "+2348050000001", Role.MECHANIC, "yaba", "#D35400"),
    ("autofix", "Babatunde Salami", "AutoFix Surulere", "autofix.surulere@demo.ng", "+2348050000002", Role.MECHANIC, "surulere", "#2874A6"),
    ("coolair", "Kelechi Uche", "CoolAir Auto AC & Electrical", "coolair@demo.ng", "+2348050000003", Role.MECHANIC, "vi_ligali", "#17A589"),
    ("ikeja_panel", "Sunday Afolabi", "Ikeja Panel & Paint", "ikeja.panel@demo.ng", "+2348050000004", Role.MECHANIC, "ikeja_gra", "#A93226"),
    ("ajah_autocare", "Yemi Coker", "Ajah AutoCare", "ajah.autocare@demo.ng", "+2348050000005", Role.MECHANIC, "ajah", "#5B2C6F"),
    ("wuse_clinic", "Abubakar Sani", "Wuse Auto Clinic", "wuse.clinic@demo.ng", "+2348050000006", Role.MECHANIC, "abj_wuse2", "#117864"),
    # Vulcanizers (tyre repair): mechanics whose services use the "vulcanizer" category.
    ("lekki_vulcanizer", "Emeka Nwosu", "Lekki Vulcanizer & Tyre Care", "lekki.vulcanizer@demo.ng", "+2348050000007", Role.MECHANIC, "lekki_fola_osibo", "#0E6655"),
    ("garki_tyre_clinic", "Haruna Bello", "Garki Tyre Clinic", "garki.tyres@demo.ng", "+2348050000008", Role.MECHANIC, "abj_garki", "#873600"),
    # Towing and haulage
    ("fastlane", "Musa Ibrahim", "FastLane Towing", "fastlane@demo.ng", "+2348060000001", Role.HAULAGE_PROVIDER, "lekki_toll", "#F1C40F"),
    ("eko_recovery", "Gbenga Ojo", "Eko Recovery Services", "eko.recovery@demo.ng", "+2348060000002", Role.HAULAGE_PROVIDER, "maryland", "#CB4335"),
    ("apapa_haulage", "Chinedu Obi", "Apapa Heavy Haulage", "apapa.haulage@demo.ng", "+2348060000003", Role.HAULAGE_PROVIDER, "apapa", "#34495E"),
    # Insurers
    ("saferoad", "Sade Williams", "SafeRoad Insurance", "cover@demo.ng", "+2348070000001", Role.INSURER, "vi_adeola_odeku", "#1A5276"),
    ("shield", "Olumide Martins", "Shield Motor Assurance", "shield.assurance@demo.ng", "+2348070000002", Role.INSURER, "ikoyi_awolowo", "#145A32"),
    ("harmony", "Zainab Abdullahi", "Harmony General Insurance", "harmony.insure@demo.ng", "+2348070000003", Role.INSURER, "abj_cbd", "#7B241C"),
]  # fmt: skip

# A parts seller who has just signed up and uploaded KYC documents: fills the admin's
# KYC review queue. Not approved, so nothing of theirs can go live yet.
PENDING_KYC_BUSINESS = (
    "alaba_spares", "Obinna Nnaji", "Alaba Trade Spares", "alaba.spares@demo.ng",
    "+2348040000006", Role.PARTS_PROVIDER, "apapa", "#566573",
)  # fmt: skip

# Bank accounts for payouts: (bank name, bank code, account number). Numbers are fictional.
BANKS = {
    "lekki_autos": ("Guaranty Trust Bank", "058", "0123456781"),
    "ikeja_hub": ("Zenith Bank", "057", "1012345672"),
    "berger_mart": ("Access Bank", "044", "0712345673"),
    "ngozi_parts": ("First Bank of Nigeria", "011", "3012345674"),
    "apapa_tyres": ("United Bank for Africa", "033", "2012345675"),
    "ikeja_genuine": ("Guaranty Trust Bank", "058", "0123456786"),
    "garki_spares": ("Zenith Bank", "057", "1012345677"),
    "ola_motors": ("Moniepoint MFB", "50515", "5012345678"),
    "coolair": ("Access Bank", "044", "0712345679"),
    "ajah_autocare": ("OPay", "999992", "8012345670"),
    "wuse_clinic": ("First Bank of Nigeria", "011", "3012345671"),
    "fastlane": ("Guaranty Trust Bank", "058", "0123456782"),
    "saferoad": ("Stanbic IBTC Bank", "221", "0012345683"),
}

# Mechanic working hours: Monday-Friday with a lunch break, Saturday half day.
WEEKDAY_HOURS = [(8 * 60, 13 * 60), (14 * 60, 18 * 60)]
SATURDAY_HOURS = [(9 * 60, 14 * 60)]


def working_week(saturday: bool = True) -> list[dict]:
    windows = [
        {"weekday": d, "start_minute": s, "end_minute": e}
        for d in range(5)
        for s, e in WEEKDAY_HOURS
    ]
    if saturday:
        windows += [{"weekday": 5, "start_minute": s, "end_minute": e} for s, e in SATURDAY_HOURS]
    return windows


# --- Vehicles for sale ----------------------------------------------------------------------
# key: dict(seller, place, title, price (naira), attributes, vin, photos, description,
#           status: live | reserved | sold | pending, age_days: how long ago it was listed)
def _car(make, model, year, km, usage, condition, colour, engine, fuel="Petrol",
         transmission="Automatic", spec="", body="Sedan") -> dict:  # fmt: skip
    return {
        "make": make, "model": model, "year": year, "mileage_km": km, "usage": usage,
        "condition": condition, "color": colour, "engine": engine, "fuel": fuel,
        "transmission": transmission, "spec": spec, "body_type": body,
    }  # fmt: skip


VEHICLES: dict[str, dict] = {
    # Lekki Autos: big, verified dealer on Admiralty Way.
    "camry_2018": dict(
        seller="lekki_autos", place="lekki_admiralty", age_days=12, price=27_500_000,
        title="2018 Toyota Camry XLE",
        attributes=_car("Toyota", "Camry", 2018, 64_000, "Foreign Used", "Excellent", "Celestial Silver", "2.5L 4-cylinder", spec="XLE"),
        vin=vin("4T1B11HK", 2018, "U", 412_337),
        photos=["veh-camry-2018-1", "veh-camry-2018-2", "veh-camry-2018-3"],
        description=(
            "Clean US-spec Camry XLE, cleared through Apapa in October with full duty papers. "
            "Leather seats, blind-spot monitor, reverse camera and adaptive cruise control all "
            "working. Two new front tyres, fresh oil service. No accident history on the "
            "Carfax report, which we will show you at the showroom. Inspection welcome."
        ),
    ),
    "prado_2019": dict(
        seller="lekki_autos", place="lekki_admiralty", age_days=20, price=92_000_000,
        title="2019 Toyota Land Cruiser Prado VX",
        attributes=_car("Toyota", "Land Cruiser Prado", 2019, 58_000, "Foreign Used", "Excellent", "Pearl White", "4.0L V6", spec="VX", body="SUV"),
        vin=vin("JTEBH3FJ", 2019, "K", 103_884),
        photos=["veh-prado-2019-1", "veh-prado-2019-2", "veh-prado-2019-3"],
        description=(
            "GCC-spec Prado VX with sunroof, 7 seats, cool box and rear entertainment. "
            "Full service history from the dealer in Dubai. Underbody is clean, no flood or "
            "sand damage. Custom duty fully paid. Price slightly negotiable for serious buyers."
        ),
    ),
    "rx350_2020": dict(
        seller="lekki_autos", place="lekki_admiralty", age_days=6, price=68_000_000,
        title="2020 Lexus RX 350 F Sport",
        attributes=_car("Lexus", "RX 350", 2020, 41_000, "Foreign Used", "Excellent", "Obsidian Black", "3.5L V6", spec="F Sport", body="SUV"),
        vin=vin("2T2YZMDA", 2020, "C", 220_871),
        photos=["veh-rx350-2020-1", "veh-rx350-2020-2", "veh-rx350-2020-3"],
        description=(
            "F Sport package with adaptive suspension, heads-up display, Mark Levinson sound "
            "and panoramic roof. One owner in Texas, clean title. Arrived last month; we have "
            "done the first service and replaced the wiper blades. Viewing at our Lekki showroom."
        ),
    ),
    "corolla_2023": dict(
        seller="lekki_autos", place="lekki_admiralty", age_days=30, price=58_500_000,
        title="2023 Toyota Corolla 1.8 LE (brand new)",
        attributes=_car("Toyota", "Corolla", 2023, 15, "New", "Excellent", "Super White", "1.8L 4-cylinder", spec="LE"),
        vin=vin("NMTBR3BE", 2023, "T", 30_412),
        photos=["veh-corolla-2023"],
        description=(
            "Brand new Corolla supplied through the authorised Toyota channel, with 3 years or "
            "100,000 km manufacturer warranty and free first three services. Plate registration "
            "can be arranged for you. Other colours available on order."
        ),
    ),
    "gle_2019": dict(
        seller="lekki_autos", place="lekki_admiralty", age_days=25, price=72_000_000,
        title="2019 Mercedes-Benz GLE 350 4MATIC",
        attributes=_car("Mercedes-Benz", "GLE 350", 2019, 52_000, "Foreign Used", "Very Good", "Selenite Grey", "3.5L V6", spec="4MATIC", body="SUV"),
        vin=vin("4JGDA5HB", 2019, "A", 128_455),
        photos=["veh-gle350-2019"],
        description=(
            "AMG line exterior, 360 camera, Burmester audio and air suspension. Small scuff on "
            "the rear bumper (shown in the photos). A buyer has paid a holding deposit at the "
            "showroom, so it is reserved for now."
        ),
    ),
    # Ikeja Auto Hub: big dealer on Obafemi Awolowo Way.
    "highlander_2021": dict(
        seller="ikeja_hub", place="ikeja_oba_awolowo", age_days=9, price=64_000_000,
        title="2021 Toyota Highlander XLE",
        attributes=_car("Toyota", "Highlander", 2021, 37_000, "Foreign Used", "Excellent", "Blueprint Blue", "3.5L V6", spec="XLE", body="SUV"),
        vin=vin("5TDGZRBH", 2021, "S", 46_120),
        photos=["veh-highlander-2021"],
        description=(
            "Third-row seating for 8, captain's chairs option not fitted. Toyota Safety Sense, "
            "wireless charging, Apple CarPlay and Android Auto. Clean title, non-smoker. Car is "
            "at our Ikeja yard and can be inspected by your own mechanic."
        ),
    ),
    "rav4_2019": dict(
        seller="ikeja_hub", place="ikeja_oba_awolowo", age_days=15, price=38_500_000,
        title="2019 Toyota RAV4 XLE",
        attributes=_car("Toyota", "RAV4", 2019, 49_000, "Foreign Used", "Very Good", "Magnetic Grey", "2.5L 4-cylinder", spec="XLE", body="SUV"),
        vin=vin("2T3P1RFV", 2019, "W", 210_368),
        photos=["veh-rav4-2019"],
        description=(
            "Fuel-efficient RAV4 with sunroof, push start and lane-keeping assist. Recently "
            "serviced, all four tyres at 70 percent. Minor stone chips on the bonnet, otherwise "
            "very clean."
        ),
    ),
    "es350_2018": dict(
        seller="ikeja_hub", place="ikeja_oba_awolowo", age_days=33, price=39_000_000,
        title="2018 Lexus ES 350",
        attributes=_car("Lexus", "ES 350", 2018, 61_000, "Foreign Used", "Very Good", "Atomic Silver", "3.5L V6"),
        vin=vin("JTHBK1GG", 2018, "2", 300_552),
        photos=["veh-es350-2018"],
        description=(
            "Quiet, comfortable executive saloon. Ventilated seats, navigation, reverse camera. "
            "Service records available. AC is very cold and the gearbox shifts smoothly."
        ),
    ),
    "accord_2017": dict(
        seller="ikeja_hub", place="ikeja_oba_awolowo", age_days=40, price=21_500_000,
        title="2017 Honda Accord Sport",
        attributes=_car("Honda", "Accord", 2017, 72_000, "Foreign Used", "Very Good", "Modern Steel", "2.4L 4-cylinder", spec="Sport"),
        vin=vin("1HGCR2F5", 2017, "A", 112_906),
        photos=["veh-accord-2017"],
        description=(
            "Sport trim with 19-inch alloys, paddle shifters and LaneWatch camera. Timing chain "
            "engine, no major repairs needed. New battery fitted last week."
        ),
    ),
    "c300_2017": dict(
        seller="ikeja_hub", place="ikeja_oba_awolowo", age_days=18, price=29_000_000,
        title="2017 Mercedes-Benz C300",
        attributes=_car("Mercedes-Benz", "C300", 2017, 66_000, "Foreign Used", "Very Good", "Polar White", "2.0L turbo 4-cylinder"),
        vin=vin("55SWF4JB", 2017, "U", 204_771),
        photos=["veh-c300-2017"],
        description=(
            "Premium package, ambient lighting, panoramic roof and keyless go. Diagnostics "
            "scan shows no fault codes. Brake pads and discs replaced at 60,000 km."
        ),
    ),
    "edge_2016": dict(
        seller="ikeja_hub", place="ikeja_oba_awolowo", age_days=55, price=16_800_000, status="sold",
        title="2016 Ford Edge SEL",
        attributes=_car("Ford", "Edge", 2016, 88_000, "Foreign Used", "Good", "Magnetic Grey", "2.0L EcoBoost", spec="SEL", body="SUV"),
        vin=vin("2FMPK3J9", 2016, "B", 515_032),
        photos=["veh-edge-2016"],
        description="Spacious SUV with SYNC 3, heated seats and power tailgate. Sold to a walk-in customer.",
    ),
    # Eko Prestige Autos: Victoria Island.
    "gx460_2016": dict(
        seller="eko_prestige", place="vi_akin_adesola", age_days=22, price=48_000_000,
        title="2016 Lexus GX 460 Luxury",
        attributes=_car("Lexus", "GX 460", 2016, 94_000, "Foreign Used", "Very Good", "Starfire Pearl", "4.6L V8", spec="Luxury", body="SUV"),
        vin=vin("JTJJM7BX", 2016, "5", 154_208),
        photos=["veh-gx460-2016"],
        description=(
            "Body-on-frame V8 that handles Lagos roads and the occasional flooded street with "
            "ease. Third row, crawl control, Mark Levinson audio. Suspension recently refreshed."
        ),
    ),
    "e350_2016": dict(
        seller="eko_prestige", place="vi_akin_adesola", age_days=28, price=24_500_000,
        title="2016 Mercedes-Benz E350",
        attributes=_car("Mercedes-Benz", "E350", 2016, 103_000, "Nigerian Used", "Good", "Obsidian Black", "3.5L V6"),
        vin=vin("WDDHF5KB", 2016, "B", 233_917),
        photos=["veh-e350-2016"],
        description=(
            "Registered in Lagos since 2018, one corporate owner, driven by a company driver "
            "and serviced at the dealership. Original paint on most panels, documents complete."
        ),
    ),
    "crv_2017": dict(
        seller="eko_prestige", place="vi_akin_adesola", age_days=14, price=23_000_000,
        title="2017 Honda CR-V EX",
        attributes=_car("Honda", "CR-V", 2017, 69_000, "Foreign Used", "Very Good", "Lunar Silver", "1.5L turbo 4-cylinder", spec="EX", body="SUV"),
        vin=vin("2HKRW2H5", 2017, "H", 610_484),
        photos=["veh-crv-2017"],
        description=(
            "Practical family SUV with a large boot, remote start, sunroof and Honda Sensing. "
            "Clean interior, no smell, no warning lights."
        ),
    ),
    "peugeot3008_2023": dict(
        seller="eko_prestige", place="vi_akin_adesola", age_days=35, price=68_500_000,
        title="2023 Peugeot 3008 GT Line (brand new)",
        attributes=_car("Peugeot", "3008", 2023, 25, "New", "Excellent", "Vertigo Blue", "1.6L turbo 4-cylinder", spec="GT Line", body="SUV"),
        vin=vin("VF3MCYHZ", 2023, "S", 81_532),
        photos=[],
        description=(
            "Brand new with i-Cockpit digital dash, 360 camera and full LED lights. Comes with "
            "manufacturer warranty and free servicing for 2 years at authorised workshops."
        ),
    ),
    # Berger Car Mart: small dealer at Ojodu Berger, mostly Nigerian used.
    "corolla_2015": dict(
        seller="berger_mart", place="berger", age_days=50, price=11_800_000,
        title="2015 Toyota Corolla LE",
        attributes=_car("Toyota", "Corolla", 2015, 118_000, "Nigerian Used", "Good", "Classic Silver", "1.8L 4-cylinder", spec="LE"),
        vin=vin("2T1BURHE", 2015, "C", 359_118),
        photos=["veh-corolla-2015"],
        description=(
            "Second owner, registered 2017. Economical and reliable. AC works well, gearbox "
            "smooth, new shocks at the front. Minor dents on the rear door."
        ),
    ),
    "venza_2011": dict(
        seller="berger_mart", place="berger", age_days=16, price=9_500_000,
        title="2011 Toyota Venza",
        attributes=_car("Toyota", "Venza", 2011, 146_000, "Nigerian Used", "Good", "Sandy Beach Metallic", "2.7L 4-cylinder", body="Crossover"),
        vin=vin("4T3ZA3BB", 2011, "U", 41_955),
        photos=["veh-venza-2011"],
        description=(
            "Strong 2.7 engine, no oil leak, thumb start upgrade fitted. Bought brand new in "
            "the US and imported 2014. Interior is tidy; one tyre needs changing soon."
        ),
    ),
    "accord_2013": dict(
        seller="berger_mart", place="berger", age_days=26, price=8_900_000,
        title="2013 Honda Accord EX",
        attributes=_car("Honda", "Accord", 2013, 151_000, "Nigerian Used", "Fair", "Crystal Black", "2.4L 4-cylinder", spec="EX"),
        vin=vin("1HGCR2F8", 2013, "A", 27_614),
        photos=["veh-accord-2013"],
        description=(
            "Clean Nigerian-used Accord, first body. Engine and gear are perfect. AC compressor "
            "replaced in 2025. Some wear on the driver seat; priced to sell."
        ),
    ),
    "sienna_2014": dict(
        seller="berger_mart", place="berger", age_days=11, price=17_500_000,
        title="2014 Toyota Sienna LE (8 seater)",
        attributes=_car("Toyota", "Sienna", 2014, 121_000, "Foreign Used", "Good", "Predawn Grey", "3.5L V6", spec="LE", body="Minivan"),
        vin=vin("5TDKK3DC", 2014, "S", 418_220),
        photos=["veh-sienna-2014"],
        description=(
            "Family bus with two power sliding doors, rear AC and reverse camera. Ideal for "
            "school runs. Fresh oil change and new brake pads."
        ),
    ),
    "rx350_2015": dict(
        seller="berger_mart", place="berger", age_days=1, price=27_000_000, status="pending",
        title="2015 Lexus RX 350",
        attributes=_car("Lexus", "RX 350", 2015, 128_000, "Nigerian Used", "Good", "Silver Lining", "3.5L V6", body="SUV"),
        vin=vin("2T2BK1BA", 2015, "C", 512_874),
        photos=["veh-rx350-2015"],
        description=(
            "Just listed. Lagos registered, original documents. Gearbox and engine in good "
            "shape, AC cold. New tyres last month."
        ),
    ),
    "corolla_2014": dict(
        seller="berger_mart", place="berger", age_days=0, price=10_500_000, status="pending",
        title="2014 Toyota Corolla S",
        attributes=_car("Toyota", "Corolla", 2014, 132_000, "Nigerian Used", "Good", "Black Sand Pearl", "1.8L 4-cylinder", spec="S"),
        vin=vin("2T1BURHE", 2014, "C", 117_402),
        photos=["veh-corolla-2014"],
        # Deliberately asks buyers to move to WhatsApp: the automatic check flags it, so the
        # admin review queue shows a "contact details" warning to act on.
        description=(
            "Sport version with alloy rims and push start. Serious buyers only, WhatsApp me "
            "for more pictures and the inspection address."
        ),
    ),
    # Zone 4 Autos: Abuja.
    "hilux_2020": dict(
        seller="zone4_autos", place="abj_wuse_z4", age_days=19, price=47_000_000,
        title="2020 Toyota Hilux 2.8 GD-6 Double Cab",
        attributes=_car("Toyota", "Hilux", 2020, 58_000, "Foreign Used", "Very Good", "Glacier White", "2.8L turbo diesel", fuel="Diesel", spec="Legend", body="Pickup"),
        vin=vin("AHTKB3CD", 2020, "0", 642_118),
        photos=["veh-hilux-2020"],
        description=(
            "Tough diesel pickup, 4x4 with diff lock, tow bar and bed liner. Serviced every "
            "10,000 km. Good for site work and long trips up north."
        ),
    ),
    "elantra_2019": dict(
        seller="zone4_autos", place="abj_wuse_z4", age_days=24, price=15_500_000,
        title="2019 Hyundai Elantra SEL",
        attributes=_car("Hyundai", "Elantra", 2019, 54_000, "Foreign Used", "Very Good", "Intense Blue", "2.0L 4-cylinder", spec="SEL"),
        vin=vin("5NPD84LF", 2019, "H", 418_007),
        photos=["veh-elantra-2019"],
        description="Economical saloon with Apple CarPlay, blind-spot monitor and rear camera. Very clean.",
    ),
    "tucson_2020": dict(
        seller="zone4_autos", place="abj_wuse_z4", age_days=8, price=26_000_000,
        title="2020 Hyundai Tucson SEL",
        attributes=_car("Hyundai", "Tucson", 2020, 47_000, "Foreign Used", "Very Good", "Dazzling White", "2.0L 4-cylinder", spec="SEL", body="SUV"),
        vin=vin("KM8J33A4", 2020, "L", 133_640),
        photos=["veh-tucson-2020"],
        description="Compact SUV with heated seats, smart key and lane assist. One owner, clean title.",
    ),
    "innoson_g80": dict(
        seller="zone4_autos", place="abj_wuse_z4", age_days=31, price=39_000_000,
        title="2024 Innoson IVM G80 (brand new)",
        attributes=_car("Innoson", "IVM G80", 2024, 10, "New", "Excellent", "Silver", "2.0L 4-cylinder", body="SUV"),
        vin=vin("NGAVMG80", 2024, "N", 1_206),
        photos=[],
        description=(
            "Made in Nnewi. Brand new with factory warranty, parts readily available across "
            "the country. Spacious 7-seater suitable for family and fleet use."
        ),
    ),
    # Rivers Auto Gallery: Port Harcourt.
    "camry_2018_se": dict(
        seller="rivers_gallery", place="ph_trans_amadi", age_days=13, price=25_500_000,
        title="2018 Toyota Camry SE",
        attributes=_car("Toyota", "Camry", 2018, 79_000, "Foreign Used", "Very Good", "Midnight Black", "2.5L 4-cylinder", spec="SE"),
        vin=vin("4T1B11HK", 2018, "U", 655_120),
        photos=["veh-camry-se-2018"],
        description="Sporty SE trim with paddle shifters and black interior. Clean title, recently serviced.",
    ),
    "sorento_2017": dict(
        seller="rivers_gallery", place="ph_trans_amadi", age_days=21, price=18_500_000,
        title="2017 Kia Sorento LX",
        attributes=_car("Kia", "Sorento", 2017, 84_000, "Foreign Used", "Good", "Snow White Pearl", "2.4L 4-cylinder", spec="LX", body="SUV"),
        vin=vin("5XYPG4A3", 2017, "G", 241_066),
        photos=["veh-sorento-2017"],
        description="Seven seats, rear AC and a big boot. Gearbox recently serviced, AC very cold.",
    ),
    "pilot_2016": dict(
        seller="rivers_gallery", place="ph_trans_amadi", age_days=29, price=21_000_000,
        title="2016 Honda Pilot EX-L",
        attributes=_car("Honda", "Pilot", 2016, 98_000, "Foreign Used", "Good", "Obsidian Blue", "3.5L V6", spec="EX-L", body="SUV"),
        vin=vin("5FNYF6H5", 2016, "B", 18_402),
        photos=["veh-pilot-2016"],
        description="Leather, sunroof, 8 seats. Timing belt and water pump replaced at 90,000 km (receipts available).",
    ),
    "peugeot508_2016": dict(
        seller="rivers_gallery", place="ph_trans_amadi", age_days=44, price=10_800_000,
        title="2016 Peugeot 508 Active",
        attributes=_car("Peugeot", "508", 2016, 112_000, "Nigerian Used", "Good", "Perla Nera Black", "1.6L turbo 4-cylinder", spec="Active"),
        vin=vin("VF38DAHX", 2016, "L", 330_419),
        photos=["veh-508-2016"],
        description="Locally assembled, one owner since new. Comfortable on long drives, all documents intact.",
    ),
}  # fmt: skip


# --- Parts -------------------------------------------------------------------------------
# fits: (make, model or None, year_from, year_to)
def _part(seller, sku, title, price, brand, condition, photo, fits=(), stock=10,
          category="", part_number="", description="", status="live", age_days=20,
          low_stock=None) -> dict:  # fmt: skip
    fits = list(fits)
    attrs = {"brand": brand, "condition": condition, "category": category}
    if part_number:
        attrs["part_number"] = part_number
    if fits:
        make, model, y1, y2 = fits[0]
        attrs["make"] = make
        if model:
            attrs["model"] = model
        attrs["spec"] = "Fits " + "; ".join(
            f"{m} {mo or ''} {a or ''}{'-' if a or b else ''}{b or ''}".replace("  ", " ").strip()
            for m, mo, a, b in fits
        )
    return dict(
        seller=seller, sku=sku, title=title, price=price, attributes=attrs, photos=[photo] if photo else [],
        fits=fits, stock=stock, description=description, status=status, age_days=age_days,
        low_stock=low_stock,
    )  # fmt: skip


PARTS: dict[str, dict] = {
    # Ngozi Auto Parts (Ladipo): new aftermarket and genuine fast-movers.
    "pads_camry": _part("ngozi_parts", "NAP-BP-CAMRY", "Brake pads (front) - Toyota Camry (2018-2024)", 38_000, "Akebono", "New", "part-brake-pads-1",
                        [("Toyota", "Camry", 2018, 2024)], stock=40, category="brakes", age_days=3,
                        description="Ceramic front pads, low dust and quiet. Sold as a full axle set of four pads with shims."),
    "oil_filter_toyota": _part("ngozi_parts", "NAP-OF-TOY", "Oil filter - Toyota 90915-YZZD1 (Camry, Corolla, RAV4)", 6_500, "Toyota Genuine", "New", "part-oil-filter-1",
                               [("Toyota", "Camry", 2007, 2024), ("Toyota", "Corolla", 2009, 2024), ("Toyota", "RAV4", 2006, 2024), ("Toyota", "Venza", 2009, 2016)],
                               stock=120, category="filters", part_number="90915-YZZD1", low_stock=20,
                               description="Original Toyota spin-on oil filter. Change with every oil service (5,000-7,500 km)."),
    "air_filter_accord": _part("ngozi_parts", "NAP-AF-ACCORD", "Air filter - Honda Accord (2013-2017)", 14_500, "Honda Genuine", "New", None,
                               [("Honda", "Accord", 2013, 2017)], stock=75, category="filters", part_number="17220-5A2-A00",
                               description="Engine air filter for the 2.4 litre Accord. Dusty harmattan months? Check it every service."),
    "plugs_denso": _part("ngozi_parts", "NAP-SP-DENSO4", "Spark plugs (set of 4) - Denso Iridium", 42_000, "Denso", "New", None,
                         [("Toyota", "Camry", 2012, 2017), ("Toyota", "Corolla", 2014, 2019), ("Toyota", "RAV4", 2013, 2018)], stock=30, category="ignition",
                         part_number="SK20HR11", description="Long-life iridium plugs, pre-gapped. Set of four."),
    "timing_pilot": _part("ngozi_parts", "NAP-TB-J35", "Timing belt kit - Honda Pilot / Accord V6 (J35)", 85_000, "Aisin", "New", "part-timing-belt-1",
                          [("Honda", "Pilot", 2009, 2016), ("Honda", "Accord", 2008, 2017)], stock=8, category="engine", part_number="TKH-002",
                          description="Belt, tensioner and idler pulley. Replace every 100,000 km or 7 years."),
    "wipers_bosch": _part("ngozi_parts", "NAP-WB-BOSCH", "Wiper blades (pair) - Bosch Aerotwin 24\"/19\"", 18_500, "Bosch", "New", None,
                          [("Toyota", None, None, None), ("Honda", None, None, None), ("Lexus", None, None, None)], stock=50, category="accessories",
                          description="Flat beam blades for clean, streak-free wiping in the rainy season. Universal hook adaptor included."),
    "oil_total": _part("ngozi_parts", "NAP-EO-TQ9000", "Engine oil 5W-40 fully synthetic (4 litres) - Total Quartz 9000", 36_000, "TotalEnergies", "New", None,
                       stock=60, category="oils", description="Fully synthetic for petrol and diesel engines. Genuine stock from the official distributor."),
    "pads_corolla": _part("ngozi_parts", "NAP-BP-COROLLA", "Brake pads (front) - Toyota Corolla (2014-2019)", 26_000, "TRW", "New", "part-brake-pads-2",
                          [("Toyota", "Corolla", 2014, 2019)], stock=35, category="brakes", age_days=10,
                          description="European-made semi-metallic pads with wear indicator."),
    # Chukwudi & Sons (Ladipo): tokunbo (foreign used) and refurbished parts.
    "alternator_camry": _part("chukwudi_spares", "CSS-ALT-CAM25", "Alternator - Toyota Camry 2.5 (2012-2017), tokunbo", 120_000, "Denso", "Used", None,
                              [("Toyota", "Camry", 2012, 2017)], stock=4, category="electrical",
                              description="Tested on the bench before sale: 14.2V output. One-month warranty from us."),
    "headlamp_rx": _part("chukwudi_spares", "CSS-HL-RX16R", "Headlamp (right) - Lexus RX 350 (2016-2019), tokunbo", 285_000, "Koito", "Used", "part-headlamp-1",
                         [("Lexus", "RX 350", 2016, 2019)], stock=2, category="lighting",
                         description="Full LED unit, no cracks, all tabs intact. Clear lens. Fitting can be arranged at Ladipo."),
    "starter_corolla": _part("chukwudi_spares", "CSS-ST-COR18", "Starter motor - Toyota Corolla 1.8 (2009-2019), tokunbo", 65_000, "Denso", "Used", None,
                             [("Toyota", "Corolla", 2009, 2019)], stock=5, category="electrical", description="Tested and working. Return within 7 days if it does not fit."),
    "mirror_highlander": _part("chukwudi_spares", "CSS-MR-HL14L", "Side mirror (left, power fold) - Toyota Highlander (2014-2019)", 95_000, "Toyota Genuine", "Used", None,
                               [("Toyota", "Highlander", 2014, 2019)], stock=2, category="body", description="With indicator and blind-spot light. Glass not cracked."),
    "ac_comp_accord": _part("chukwudi_spares", "CSS-AC-ACC13", "AC compressor - Honda Accord 2.4 (2013-2017), refurbished", 210_000, "Sanden", "Refurbished", None,
                            [("Honda", "Accord", 2013, 2017)], stock=3, category="air conditioning", description="Rebuilt with new seals and clutch. Three-month warranty."),
    "tail_rx": _part("chukwudi_spares", "CSS-TL-RX16L", "Tail lamp (left) - Lexus RX 350 (2016-2019), tokunbo", 145_000, "Koito", "Used", None,
                     [("Lexus", "RX 350", 2016, 2019)], stock=1, category="lighting", description="Outer lamp on the body side. All LEDs working."),
    "fuel_pump_sienna": _part("chukwudi_spares", "CSS-FP-SIE11", "Fuel pump assembly - Toyota Sienna (2011-2016), tokunbo", 70_000, "Denso", "Used", None,
                              [("Toyota", "Sienna", 2011, 2016)], stock=3, category="fuel system", description="Complete with sender unit. Tested for pressure."),
    "cv_rav4": _part("chukwudi_spares", "CSS-CV-RAV13", "CV joint / drive shaft (front left) - Toyota RAV4 (2013-2018)", 55_000, "GKN", "Refurbished", "part-cv-joint",
                     [("Toyota", "RAV4", 2013, 2018)], stock=4, category="drivetrain", description="Rebooted and re-greased. Stops the clicking noise on full lock."),
    # Apapa Tyre & Battery Centre.
    "tyre_michelin": _part("apapa_tyres", "ATB-MIC-2155517", "Michelin Primacy 4 215/55 R17 (each)", 145_000, "Michelin", "New", None,
                           [("Toyota", "Camry", 2012, 2024), ("Honda", "Accord", 2013, 2017)], stock=32, category="tyres",
                           description="2026 production date. Price per tyre; free fitting and balancing in Apapa."),
    "tyre_bridgestone": _part("apapa_tyres", "ATB-BRI-2656517", "Bridgestone Dueler H/T 265/65 R17 (each)", 165_000, "Bridgestone", "New", None,
                              [("Toyota", "Land Cruiser Prado", 2010, 2023), ("Toyota", "Hilux", 2016, 2024), ("Lexus", "GX 460", 2010, 2023)], stock=24, category="tyres",
                              description="Highway terrain tyre for SUVs and pickups. Quiet and long-lasting."),
    "tyre_dunlop": _part("apapa_tyres", "ATB-DUN-2055516", "Dunlop SP Sport 205/55 R16 (each)", 92_000, "Dunlop", "New", None,
                         [("Toyota", "Corolla", 2014, 2019), ("Hyundai", "Elantra", 2017, 2020)], stock=40, category="tyres", description="Good wet grip for the rainy season."),
    "tyre_westlake": _part("apapa_tyres", "ATB-WES-2356517", "Westlake SU318 235/65 R17 (each)", 78_000, "Westlake", "New", None,
                           [("Toyota", "Highlander", 2014, 2019), ("Kia", "Sorento", 2016, 2020)], stock=28, category="tyres", description="Budget-friendly SUV tyre with a 2-year warranty."),
    "battery_varta": _part("apapa_tyres", "ATB-BAT-VAR70", "Varta Blue Dynamic 70Ah car battery", 115_000, "Varta", "New", "part-battery-1",
                           [("Toyota", "Camry", 2007, 2024), ("Honda", "Accord", 2008, 2022), ("Lexus", "ES 350", 2007, 2024)], stock=18, category="batteries",
                           description="Maintenance-free, 18-month warranty. Old battery exchange discount available."),
    "battery_exide": _part("apapa_tyres", "ATB-BAT-EXI100", "Exide 100Ah battery (SUVs and pickups)", 165_000, "Exide", "New", "part-battery-2",
                           [("Toyota", "Land Cruiser Prado", 2010, 2023), ("Toyota", "Hilux", 2012, 2024), ("Lexus", "GX 460", 2010, 2023)], stock=10, category="batteries",
                           description="High cranking power for diesel engines and big SUVs."),
    "battery_panasonic": _part("apapa_tyres", "ATB-BAT-PAN55", "Panasonic 55Ah maintenance-free battery", 85_000, "Panasonic", "New", "part-battery-3",
                               [("Toyota", "Corolla", 2009, 2024), ("Hyundai", "Elantra", 2011, 2022)], stock=15, category="batteries",
                               description="Japanese brand, sealed and spill-proof. Just added to our shop.", status="pending", age_days=1),
    "bearing_hilux": _part("apapa_tyres", "ATB-WB-HLX16", "Wheel bearing (front) - Toyota Hilux (2016-2023)", 48_000, "Koyo", "New", None,
                           [("Toyota", "Hilux", 2016, 2023)], stock=12, category="suspension", description="Fixes humming noise at speed."),
    # Ikeja Genuine Parts: OEM new.
    "discs_rx": _part("ikeja_genuine", "IGP-BD-RX16", "Brake discs (front pair) - Lexus RX 350 (2016-2022)", 265_000, "Lexus Genuine", "New", "part-brake-disc-1",
                      [("Lexus", "RX 350", 2016, 2022)], stock=6, category="brakes", part_number="43512-48150", description="Original Lexus rotors, sold as a pair."),
    "shocks_hilux": _part("ikeja_genuine", "IGP-SH-HLX16", "Shock absorbers (front pair) - Toyota Hilux (2016-2023)", 190_000, "KYB", "New", "part-shock-1",
                          [("Toyota", "Hilux", 2016, 2023)], stock=8, category="suspension", description="Gas-filled Excel-G shocks. Restores a firm, stable ride when loaded."),
    "radiator_corolla": _part("ikeja_genuine", "IGP-RD-COR14", "Radiator - Toyota Corolla (2014-2019)", 98_000, "Denso", "New", None,
                              [("Toyota", "Corolla", 2014, 2019)], stock=7, category="cooling", description="Aluminium core with plastic tanks. Use Toyota pink coolant."),
    "coil_2gr": _part("ikeja_genuine", "IGP-IC-2GR", "Ignition coil - Toyota/Lexus 3.5 V6 2GR (each)", 38_000, "Denso", "New", None,
                      [("Toyota", "Camry", 2007, 2017), ("Toyota", "Highlander", 2008, 2019), ("Lexus", "RX 350", 2007, 2015), ("Toyota", "Sienna", 2007, 2016)],
                      stock=24, category="ignition", part_number="90919-02250", description="Original equipment coil. Misfire on one cylinder? Swap and test."),
    "water_pump_2gr": _part("ikeja_genuine", "IGP-WP-2GR", "Water pump - Toyota/Lexus 3.5 V6 2GR-FE", 75_000, "Aisin", "New", None,
                            [("Toyota", "Highlander", 2008, 2019), ("Toyota", "Sienna", 2007, 2016), ("Lexus", "ES 350", 2007, 2018)], stock=9, category="cooling",
                            description="With gasket. Replace together with the thermostat for best results."),
    "control_arm_c300": _part("ikeja_genuine", "IGP-CA-W205", "Control arm (front lower left) - Mercedes-Benz C-Class W205", 145_000, "Lemförder", "New", None,
                              [("Mercedes-Benz", "C300", 2015, 2021)], stock=5, category="suspension", description="OE supplier part with bush and ball joint fitted."),
    "pads_c300": _part("ikeja_genuine", "IGP-BP-W205", "Brake pads (front) - Mercedes-Benz C300 W205", 78_000, "Brembo", "New", "part-brake-pads-3",
                       [("Mercedes-Benz", "C300", 2015, 2021)], stock=10, category="brakes", description="Includes wear sensor."),
    "air_filter_rx": _part("ikeja_genuine", "IGP-AF-RX16", "Air filter - Lexus RX 350 (2016-2022)", 22_000, "Lexus Genuine", "New", None,
                           [("Lexus", "RX 350", 2016, 2022)], stock=20, category="filters", part_number="17801-0P051"),
    "headlamp_corolla": _part("ikeja_genuine", "IGP-HL-COR20L", "Headlamp (left) - Toyota Corolla (2020-2023)", 310_000, "Toyota Genuine", "New", "part-headlamp-2",
                              [("Toyota", "Corolla", 2020, 2023)], stock=3, category="lighting", description="LED projector unit, brand new in box."),
    # Garki Auto Spares (Abuja).
    "pads_gx": _part("garki_spares", "GAS-BP-GX460", "Brake pads (front) - Lexus GX 460 / Toyota Prado (2010-2023)", 55_000, "Akebono", "New", "part-brake-pads-4",
                     [("Lexus", "GX 460", 2010, 2023), ("Toyota", "Land Cruiser Prado", 2010, 2023)], stock=14, category="brakes"),
    "oil_filter_gx": _part("garki_spares", "GAS-OF-1GR", "Oil filter - Lexus GX 460 / Prado 4.0 V6", 9_500, "Toyota Genuine", "New", "part-oil-filter-2",
                           [("Lexus", "GX 460", 2010, 2023), ("Toyota", "Land Cruiser Prado", 2010, 2023)], stock=40, category="filters", part_number="04152-YZZA1"),
    "shocks_prado": _part("garki_spares", "GAS-SH-PRADO", "Shock absorbers (rear pair) - Toyota Prado (2010-2023)", 160_000, "KYB", "New", "part-shock-2",
                          [("Toyota", "Land Cruiser Prado", 2010, 2023)], stock=6, category="suspension"),
    "radiator_accord": _part("garki_spares", "GAS-RD-ACC13", "Radiator - Honda Accord (2013-2017)", 115_000, "Koyorad", "New", None,
                             [("Honda", "Accord", 2013, 2017)], stock=5, category="cooling"),
    "alternator_crv": _part("garki_spares", "GAS-ALT-CRV12", "Alternator - Honda CR-V 2.4 (2012-2016), tokunbo", 95_000, "Mitsubishi Electric", "Used", None,
                            [("Honda", "CR-V", 2012, 2016)], stock=3, category="electrical", description="Bench tested. Collect in Garki or we deliver within Abuja."),
    "plugs_ngk6": _part("garki_spares", "GAS-SP-NGK6", "Spark plugs (set of 6) - NGK Laser Iridium, V6 engines", 72_000, "NGK", "New", "part-spark-plug-2",
                        [("Toyota", "Highlander", 2008, 2019), ("Lexus", "RX 350", 2007, 2022), ("Toyota", "Sienna", 2007, 2020)], stock=12, category="ignition"),
    "timing_2kd": _part("garki_spares", "GAS-TB-2KD", "Timing belt kit - Toyota Hiace / Hilux 2.5 D-4D (2KD)", 62_000, "Gates", "New", None,
                        [("Toyota", "Hilux", 2005, 2015), ("Toyota", "Hiace", 2005, 2019)], stock=7, category="engine"),
    "oil_mobil": _part("garki_spares", "GAS-EO-MOB3000", "Engine oil 5W-40 (4 litres) - Mobil Super 3000", 34_000, "Mobil", "New", None,
                       stock=45, category="oils", description="Full synthetic. Sealed cans from the Abuja distributor."),
}  # fmt: skip


# --- Mechanic services -----------------------------------------------------------------------
# (mechanic, title, price, category, minutes, pricing, photo, description)
SERVICES: dict[str, tuple] = {
    "ola_full_service": ("ola_motors", "Full service (oil, filters and 40-point inspection)", 65_000, "servicing", 120, "fixed", "svc-servicing-1",
                         "Synthetic oil (up to 5 litres), oil and air filters, brake and suspension check, fluid top-ups and a written report. Most cars done in about 2 hours."),
    "ola_diagnostics": ("ola_motors", "Engine diagnostics (OBD scan and report)", 20_000, "diagnostics", 60, "fixed", None,
                        "Computer scan with a dealer-level tool, live data check and a plain-English report of what needs fixing and what can wait."),
    "ola_brakes": ("ola_motors", "Brake pads replacement (labour, per axle)", 15_000, "brakes", 90, "fixed", "svc-brakes-1",
                   "Fitting of pads you buy or we source. Includes cleaning, lubricating sliders and a road test."),
    "autofix_alignment": ("autofix", "Wheel alignment and balancing (4 wheels)", 18_000, "wheel alignment", 60, "fixed", "svc-alignment",
                          "Computerised 3D alignment and wheel balancing. Fixes pulling to one side and steering vibration."),
    "autofix_suspension": ("autofix", "Suspension check and repair", 25_000, "suspension", 120, "from", "svc-suspension",
                           "Inspection of shocks, bushes, ball joints and links. Price is for the inspection and labour; parts quoted separately."),
    "autofix_brakes": ("autofix", "Brake service (pads, disc skimming, fluid)", 30_000, "brakes", 120, "fixed", None,
                       "Labour for pads, disc skimming on our lathe and brake fluid flush."),
    "coolair_regas": ("coolair", "AC gas refill and leak test", 35_000, "air conditioning", 90, "fixed", None,
                      "Vacuum, leak test with UV dye and refill with R134a or R1234yf. Your AC blowing warm air? Start here."),
    "coolair_compressor": ("coolair", "AC compressor repair or replacement", 60_000, "air conditioning", 240, "from", "svc-ac-2",
                           "Labour only. We diagnose first and send you a quote for parts before any work starts."),
    "coolair_electrical": ("coolair", "Auto electrical fault finding", 25_000, "electrical", 120, "from", "svc-electrical-1",
                           "Battery drain, dead power windows, warning lights, central locking and wiring faults."),
    "panel_respray": ("ikeja_panel", "Panel beating and respray (per panel)", 75_000, "panel beating", 480, "from", "svc-panel-1",
                      "Dent removal, filler, primer and colour-matched baked paint. Price per panel; full body work by quote."),
    "panel_bumper": ("ikeja_panel", "Bumper repair and paint", 55_000, "panel beating", 240, "from", "svc-panel-2",
                     "Plastic welding for cracked bumpers, then paint and clear coat in our spray booth."),
    "ajah_oil_change": ("ajah_autocare", "Oil change (synthetic, up to 5 litres)", 45_000, "servicing", 60, "fixed", None,
                        "Quick service while you wait in our air-conditioned lounge on the Lekki-Epe expressway."),
    "ajah_diagnostics": ("ajah_autocare", "Computer diagnostics", 15_000, "diagnostics", 60, "fixed", "svc-diagnostics-2",
                         "Full scan of engine, gearbox, ABS and airbag systems."),
    "ajah_engine": ("ajah_autocare", "Engine repair and overhaul", 150_000, "engine", 480, "from", None,
                    "Head gasket, timing, oil leaks and full overhauls. Labour from this price; we quote parts after diagnosis."),
    "wuse_full_service": ("wuse_clinic", "Full service", 70_000, "servicing", 150, "fixed", "svc-servicing-3",
                          "Oil, filters, plugs check, brake check and a 40-point inspection report."),
    "lekki_puncture": ("lekki_vulcanizer", "Puncture repair (tubeless plug or patch)", 3_000, "vulcanizer", 30, "fixed", None,
                       "Plug or inside patch for a nail or screw puncture, then a leak test and pressure check. Mobile service within Lekki for N2,000 extra."),
    "lekki_tyre_change": ("lekki_vulcanizer", "Tyre fitting and wheel balancing (per tyre)", 5_000, "vulcanizer", 30, "fixed", None,
                          "Fit tyres you bought here or elsewhere, new valve and computer balancing."),
    "garki_puncture": ("garki_tyre_clinic", "Puncture repair and tyre pressure check", 3_500, "vulcanizer", 30, "fixed", None,
                       "Tubeless plugs and patches, nitrogen or air top-up, and a check of all four tyres."),
    "garki_rim": ("garki_tyre_clinic", "Bent rim straightening", 15_000, "vulcanizer", 90, "from", None,
                  "Hydraulic straightening for steel and alloy rims after pothole damage. Price per rim; cracked rims quoted separately."),
    "wuse_diagnostics": ("wuse_clinic", "Diagnostics and fault report", 20_000, "diagnostics", 60, "fixed", "svc-electrical-2",
                         "Scan and test drive with one of our senior technicians in Wuse 2."),
}  # fmt: skip


# --- Insurance products ----------------------------------------------------------------------
# (insurer, title, starting price, cover_type, term_months, description)
INSURANCE: dict[str, tuple] = {
    "saferoad_comprehensive": ("saferoad", "Private Car Comprehensive", 350_000, "comprehensive", 12,
                               "Covers your car against accident damage, fire and theft, plus third-party injury and property damage. Premium is usually 3 to 5 percent of the car's value; we confirm after a quick inspection. Free towing within Lagos after an accident."),
    "saferoad_third_party": ("saferoad", "Third-Party Motor (statutory)", 15_000, "third_party", 12,
                             "The minimum cover required by law for every private car in Nigeria. Pays for injury to others and damage to their property. Certificate issued the same day."),
    "saferoad_tpft": ("saferoad", "Third-Party, Fire and Theft", 85_000, "third_party_fire_theft", 12,
                      "Statutory third-party cover plus protection if your car is stolen or damaged by fire."),
    "shield_comprehensive": ("shield", "Comprehensive Plus (tracker discount)", 300_000, "comprehensive", 12,
                             "Full comprehensive cover with 10 percent off when a tracker is fitted. Includes flood damage and a courtesy car for up to 7 days."),
    "shield_third_party": ("shield", "Third-Party Motor", 15_000, "third_party", 12, "Statutory third-party liability cover for private cars."),
    "shield_fleet": ("shield", "Fleet Cover (5 or more vehicles)", 1_500_000, "fleet", 12,
                     "One policy for company cars, buses and pickups. Single renewal date and a dedicated claims officer."),
    "harmony_comprehensive": ("harmony", "Motor Comprehensive", 320_000, "comprehensive", 12,
                              "Comprehensive motor insurance with claims handled from our Abuja and Port Harcourt offices."),
    "harmony_ride_hailing": ("harmony", "Ride-Hailing Driver Cover", 180_000, "commercial", 6,
                             "For cars used on ride-hailing apps: own damage, passenger liability and loss of income for up to 14 days."),
}  # fmt: skip


# --- Garages (customers' own vehicles) -------------------------------------------------------
# key: (owner, make, model, year, plate, colour, mileage, fuel, vin, service history)
# service history: (days ago, description, mileage, cost naira, workshop)
GARAGE: dict[str, tuple] = {
    "kunle_camry": ("kunle", "Toyota", "Camry", 2018, "EKY 482 KJ", "Celestial Silver", 71_200, "Petrol", vin("4T1B11HK", 2018, "U", 98_221), [
        (210, "Oil and filter change, tyre rotation", 61_500, 48_000, "Ajah AutoCare"),
        (150, "Front brake pads replaced", 64_800, 62_000, "AutoFix Surulere"),
        (95, "Battery replaced (Varta 70Ah)", 67_900, 115_000, "Apapa Tyre & Battery Centre"),
    ]),
    "kunle_rx": ("kunle", "Lexus", "RX 350", 2016, "LND 731 FX", "Nebula Grey", 98_400, "Petrol", vin("2T2BZMCA", 2016, "C", 47_310), [
        (120, "Transmission fluid service", 95_000, 85_000, "Ola Motors"),
    ]),
    "chioma_corolla": ("chioma", "Toyota", "Corolla", 2015, "KJA 204 GH", "Classic Silver", 121_000, "Petrol", VEHICLES["corolla_2015"]["vin"], []),
    "chioma_accord": ("chioma", "Honda", "Accord", 2012, "SMK 918 BC", "Taffeta White", 168_000, "Petrol", vin("1HGCP2F3", 2012, "A", 77_015), [
        (300, "AC compressor replaced", 158_000, 240_000, "CoolAir Auto AC & Electrical"),
    ]),
    "emeka_c300": ("emeka", "Mercedes-Benz", "C300", 2017, "KJA 557 AA", "Polar White", 74_000, "Petrol", vin("55SWF4JB", 2017, "U", 88_012), [
        (60, "Service B at dealer", 70_000, 280_000, "Ikeja Genuine Parts"),
    ]),
    "emeka_hilux": ("emeka", "Toyota", "Hilux", 2019, "FST 330 XY", "Glacier White", 103_000, "Diesel", vin("AHTKB3CD", 2019, "0", 501_442), []),
    "aisha_gx": ("aisha", "Lexus", "GX 460", 2016, "ABC 412 XA", "Black Onyx", 112_000, "Petrol", vin("JTJJM7BX", 2016, "5", 99_871), [
        (75, "Rear air suspension replaced with coil springs", 108_000, 420_000, "Wuse Auto Clinic"),
    ]),
    "tobi_corolla": ("tobi", "Toyota", "Corolla", 2013, "EPE 116 AE", "Black Sand Pearl", 176_000, "Petrol", vin("2T1BU4EE", 2013, "C", 64_119), []),
    "ifeoma_sorento": ("ifeoma", "Kia", "Sorento", 2017, "PHC 338 RV", "Titanium Silver", 91_000, "Petrol", vin("5XYPG4A3", 2017, "G", 112_877), []),
    "segun_sienna": ("segun", "Toyota", "Sienna", 2012, "AKD 905 GG", "Silver Sky", 189_000, "Petrol", vin("5TDKK3DC", 2012, "S", 220_064), [
        (160, "Engine oil and filter change", 181_000, 52_000, "AutoFix Surulere"),
    ]),
    "segun_elantra": ("segun", "Hyundai", "Elantra", 2019, "KTU 210 HD", "Symphony Silver", 63_000, "Petrol", vin("5NPD84LF", 2019, "H", 301_665), []),
    "halima_crv": ("halima", "Honda", "CR-V", 2016, "LND 448 KA", "Modern Steel", 102_000, "Petrol", vin("2HKRM4H7", 2016, "H", 516_390), []),
}  # fmt: skip
