import json
import math
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
RAW_PATH = BASE_DIR / "ub-osm-raw.json"
OUT_PATH = BASE_DIR / "ub-landmarks.json"

# Local metric origin: Lapangan Rektorat / Bundaran UB, Kampus I Jl. Veteran Malang
ORIGIN_LAT = -7.9525
ORIGIN_LON = 112.6138
METERS_PER_DEG_LAT = 110574.0
METERS_PER_DEG_LON = 111320.0 * math.cos(math.radians(ORIGIN_LAT))


def latlon_to_local(lat: float, lon: float) -> tuple[float, float, float]:
    """Convert lat/lon to local metric coords.
    Returns (localX_east, localZ_south_threejs, blenderY_north).
    """
    east = (lon - ORIGIN_LON) * METERS_PER_DEG_LON
    north = (lat - ORIGIN_LAT) * METERS_PER_DEG_LAT
    south = -north
    return round(east, 2), round(south, 2), round(north, 2)


# Verified master catalog of Kampus I UB Veteran Malang landmarks, faculties, and gates.
# Each entry maps directly to its real OpenStreetMap element (osmRef) from data/ub-osm-raw.json
# so positions match real-world Kampus I UB 1:1.
MASTER_CATALOG = [
    {
        "id": "gapura-veteran",
        "name": "Gapura Utama Universitas Brawijaya",
        "shortName": "Gapura UB",
        "category": "gerbang",
        "tier": "hero",
        "osmRef": "way/1189283906",
        "fallback": (-7.955840, 112.613334),
        "description": "Pintu gerbang utama ikonik Kampus I UB di Jl. Veteran dengan arsitektur bata merah terakota dan ornamen klasik khas Brawijaya.",
    },
    {
        "id": "bundaran-ub",
        "name": "Bundaran Tugu UB",
        "shortName": "Bundaran",
        "category": "landmark",
        "tier": "hero",
        "osmRef": "way/226021667",
        "fallback": (-7.952610, 112.614440),
        "description": "Simpul lalu lintas utama di jantung kampus yang menghubungkan poros Jl. Veteran, Lapangan Rektorat, FEB, FILKOM, dan Samantha Krida.",
    },
    {
        "id": "rektorat",
        "name": "Gedung Rektorat Universitas Brawijaya",
        "shortName": "Rektorat",
        "category": "landmark",
        "tier": "hero",
        "osmRef": "relation/21205466",
        "fallback": (-7.952319, 112.613061),
        "description": "Pusat administrasi dan pimpinan universitas yang berdiri megah menghadap Lapangan Rektorat di poros tengah kampus.",
    },
    {
        "id": "rektorat-lama",
        "name": "Gedung Rektorat Lama",
        "shortName": "Rektorat Lama",
        "category": "landmark",
        "tier": "hero",
        "osmRef": "relation/16086993",
        "fallback": (-7.952269, 112.612658),
        "description": "Bagian historis kompleks Rektorat UB yang terhubung langsung dengan Gedung Rektorat utama melalui koridor penghubung.",
    },
    {
        "id": "lapangan-rektorat",
        "name": "Lapangan Rektorat UB",
        "shortName": "Lap. Rektorat",
        "category": "landmark",
        "tier": "hero",
        "osmRef": "way/395819947",
        "fallback": (-7.952555, 112.614055),
        "description": "Alun-alun terbuka di depan Gedung Rektorat untuk upacara, kegiatan kemahasiswaan, dan titik kumpul ikonik mahasiswa UB.",
    },
    {
        "id": "widyaloka",
        "name": "Gedung Widyaloka",
        "shortName": "Widyaloka",
        "category": "landmark",
        "tier": "hero",
        "osmRef": "way/395819952",
        "fallback": (-7.951754, 112.613574),
        "description": "Gedung konvensi dan auditorium resmi UB di sisi utara Lapangan Rektorat untuk seminar, kuliah tamu, dan seremoni universitas.",
    },
    {
        "id": "perpustakaan-pusat",
        "name": "Perpustakaan Pusat Brawijaya",
        "shortName": "Perpus Pusat",
        "category": "fasilitas",
        "tier": "hero",
        "osmRef": "relation/17960607",
        "fallback": (-7.953234, 112.613714),
        "description": "Pusat sumber belajar, literatur cetak maupun digital, serta ruang baca modern yang berdiri tepat di selatan Lapangan Rektorat.",
    },
    {
        "id": "masjid-raden-patah",
        "name": "Masjid Raden Patah (MRP)",
        "shortName": "MRP",
        "category": "ibadah",
        "tier": "hero",
        "osmRef": "way/395819948",
        "fallback": (-7.951674, 112.615517),
        "description": "Masjid utama kampus dengan kubah dan menara megah serta pelataran luas yang menjadi pusat ibadah dan kegiatan keislaman civitas akademika.",
    },
    {
        "id": "samantha-krida",
        "name": "Gedung Samantha Krida (Samkri)",
        "shortName": "Samkri",
        "category": "fasilitas",
        "tier": "hero",
        "osmRef": "way/395819942",
        "fallback": (-7.952937, 112.616073),
        "description": "Gedung serbaguna terbesar di UB yang menjadi lokasi wisuda, konser, pameran, dan acara skala nasional.",
    },
    {
        "id": "gor-pertamina",
        "name": "GOR Pertamina UB",
        "shortName": "GOR Pertamina",
        "category": "olahraga",
        "tier": "hero",
        "osmRef": "way/395819941",
        "fallback": (-7.953503, 112.616443),
        "description": "Gelanggang olahraga indoor utama Universitas Brawijaya untuk basket, futsal, bulu tangkis, dan berbagai turnamen mahasiswa.",
    },
    {
        "id": "student-center",
        "name": "Gedung UKM / Student Center",
        "shortName": "UKM / SC",
        "category": "fasilitas",
        "tier": "detailed",
        "osmRef": "way/403233860",
        "fallback": (-7.952043, 112.616191),
        "description": "Pusat aktivitas Unit Kegiatan Mahasiswa (UKM) dan ruang kolaborasi mahasiswa yang berdekatan dengan Masjid Raden Patah dan Samkri.",
    },
    {
        "id": "filkom",
        "name": "Fakultas Ilmu Komputer (FILKOM)",
        "shortName": "FILKOM",
        "category": "fakultas",
        "tier": "hero",
        "osmRef": "way/249845784",
        "fallback": (-7.954001, 112.614533),
        "description": "Kompleks gedung modern Fakultas Ilmu Komputer (Gedung A, F, G, H, GKM, dan Gedung Riset Bersama) di selatan Bundaran UB.",
    },
    {
        "id": "fk",
        "name": "Fakultas Kedokteran (FK)",
        "shortName": "FK",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395819936",
        "fallback": (-7.953864, 112.613199),
        "description": "Kompleks Fakultas Kedokteran di poros tengah selatan dekat Jl. Veteran yang terdiri dari gedung pendidikan, GPB, GPP, dan laboratorium.",
    },
    {
        "id": "fkg",
        "name": "Fakultas Kedokteran Gigi (FKG) & RSGM",
        "shortName": "FKG",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395819955",
        "fallback": (-7.955724, 112.614325),
        "description": "Fakultas Kedokteran Gigi beserta Rumah Sakit Gigi dan Mulut (RSGM) di sisi selatan dekat koridor Jl. Veteran.",
    },
    {
        "id": "fh",
        "name": "Fakultas Hukum (FH)",
        "shortName": "FH",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395819934",
        "fallback": (-7.951153, 112.613511),
        "description": "Kompleks Fakultas Hukum (Gedung A, B, C) di sebelah utara Gedung Rektorat dan Widyaloka.",
    },
    {
        "id": "feb",
        "name": "Fakultas Ekonomi dan Bisnis (FEB)",
        "shortName": "FEB",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/438095296",
        "fallback": (-7.951831, 112.614082),
        "description": "Kompleks gedung bertingkat Fakultas Ekonomi dan Bisnis di sebelah utara Bundaran UB dengan fasad bersih modern.",
    },
    {
        "id": "fia",
        "name": "Fakultas Ilmu Administrasi (FIA)",
        "shortName": "FIA",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395824768",
        "fallback": (-7.949744, 112.614643),
        "description": "Kompleks Fakultas Ilmu Administrasi (Gedung A–E, Galeri, GOR) di sisi utara kampus dekat Jl. Soekarno-Hatta.",
    },
    {
        "id": "fisip",
        "name": "Fakultas Ilmu Sosial dan Ilmu Politik (FISIP)",
        "shortName": "FISIP",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395862492",
        "fallback": (-7.950503, 112.611804),
        "description": "Kompleks Fakultas Ilmu Sosial dan Ilmu Politik (Gedung A, B, C, Junction) di sisi barat laut kampus.",
    },
    {
        "id": "fib",
        "name": "Fakultas Ilmu Budaya (FIB)",
        "shortName": "FIB",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395862507",
        "fallback": (-7.951709, 112.612593),
        "description": "Fakultas Ilmu Budaya (Gedung A & B) di barat laut Gedung Rektorat yang berdampingan dengan kawasan Teknik dan FMIPA.",
    },
    {
        "id": "fmipa",
        "name": "Fakultas MIPA (FSTeM)",
        "shortName": "FMIPA",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395862503",
        "fallback": (-7.951214, 112.611788),
        "description": "Kompleks MIPA / Sains (Gedung Graha Sainta, Biologi, Fisika, Kimia, Biomol, Hutan MIPA) di sisi barat kampus.",
    },
    {
        "id": "ft",
        "name": "Fakultas Teknik (FT)",
        "shortName": "FT",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395824776",
        "fallback": (-7.948921, 112.613804),
        "description": "Kawasan luas Fakultas Teknik di bagian utara kampus (Arsitektur, Sipil, Mesin, Elektro, Pengairan, Industri, Kimia, PWK).",
    },
    {
        "id": "fp",
        "name": "Fakultas Pertanian (FP / FBiPK)",
        "shortName": "FP",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395824780",
        "fallback": (-7.953892, 112.612153),
        "description": "Kompleks Fakultas Pertanian (tercatat juga sebagai FBiPK di OSM) di sisi barat daya dekat Bundaran dan FK.",
    },
    {
        "id": "fapet",
        "name": "Fakultas Peternakan (Fapet / FTAB)",
        "shortName": "Fapet",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395819960",
        "fallback": (-7.952429, 112.615150),
        "description": "Kompleks Fakultas Peternakan (tercatat sebagai FTAB Gedung A–E di OSM) di timur Lapangan Rektorat dekat Samantha Krida.",
    },
    {
        "id": "fpik",
        "name": "Fakultas Perikanan dan Ilmu Kelautan (FPIK)",
        "shortName": "FPIK",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/1047363317",
        "fallback": (-7.953196, 112.611502),
        "description": "Kompleks FPIK (Gedung A–H & Laboratorium) di sisi barat kampus dekat kawasan FTP dan Pertanian.",
    },
    {
        "id": "ftp",
        "name": "Fakultas Teknologi Pertanian (FTP / FAST)",
        "shortName": "FTP",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/395862494",
        "fallback": (-7.951785, 112.611155),
        "description": "Kompleks Fakultas Teknologi Pertanian (tercatat sebagai FAST di OSM) di sisi barat kampus berdekatan dengan FPIK dan FMIPA.",
    },
    {
        "id": "vokasi",
        "name": "Fakultas Vokasi UB",
        "shortName": "Vokasi",
        "category": "fakultas",
        "tier": "detailed",
        "osmRef": "way/561397426",
        "fallback": (-7.955397, 112.616127),
        "description": "Gedung Fakultas Vokasi Universitas Brawijaya beserta Kantor Pusat Vokasi di sisi tenggara dekat koridor Jl. Veteran.",
    },
    {
        "id": "gerbang-watugong",
        "name": "Gerbang Watugong",
        "shortName": "Gerbang Watugong",
        "category": "gerbang",
        "tier": "detailed",
        "osmRef": "way/1189283911",
        "fallback": (-7.948950, 112.611703),
        "description": "Akses gerbang barat laut kampus yang terhubung langsung ke kawasan Jl. Watugong.",
    },
    {
        "id": "gerbang-soehat",
        "name": "Gerbang Soekarno-Hatta (Suhat)",
        "shortName": "Gerbang Suhat",
        "category": "gerbang",
        "tier": "detailed",
        "osmRef": "way/1189283908",
        "fallback": (-7.950426, 112.615065),
        "description": "Pintu masuk timur laut UB dari arah Jl. Soekarno-Hatta dan Jl. MT Haryono yang ramai dilalui mahasiswa.",
    },
    {
        "id": "gerbang-bni-veteran",
        "name": "Gerbang BNI Veteran",
        "shortName": "Gerbang BNI",
        "category": "gerbang",
        "tier": "detailed",
        "osmRef": "way/1189283907",
        "fallback": (-7.955184, 112.615465),
        "description": "Akses gerbang selatan sisi timur dari Jl. Veteran menuju kawasan FILKOM, FKG, dan Vokasi.",
    },
    {
        "id": "gerbang-bethek",
        "name": "Gerbang Bethek (Jl. Mayjen Panjaitan)",
        "shortName": "Gerbang Bethek",
        "category": "gerbang",
        "tier": "detailed",
        "osmRef": "way/1189283909",
        "fallback": (-7.951538, 112.616610),
        "description": "Akses gerbang timur kampus yang terhubung ke kawasan Bethek / Jl. Mayjen Panjaitan.",
    },
]


def centroid_of_way(way: dict, nodes: dict[int, tuple[float, float]]) -> tuple[float, float] | None:
    pts = [nodes[nid] for nid in way.get("nodes", []) if nid in nodes]
    if not pts:
        return None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def centroid_of_relation(
    rel: dict,
    ways: dict[int, dict],
    nodes: dict[int, tuple[float, float]],
) -> tuple[float, float] | None:
    pts = []
    for m in rel.get("members", []):
        if m.get("type") == "way" and m["ref"] in ways:
            pts.extend(nodes[nid] for nid in ways[m["ref"]].get("nodes", []) if nid in nodes)
        elif m.get("type") == "node" and m["ref"] in nodes:
            pts.append(nodes[m["ref"]])
    if not pts:
        return None
    return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)


def main() -> int:
    if not RAW_PATH.exists():
        raise FileNotFoundError(f"Missing {RAW_PATH}. Run fetch_ub_osm.py first.")

    raw = json.loads(RAW_PATH.read_text(encoding="utf-8"))
    elements = raw.get("elements", [])

    nodes: dict[int, tuple[float, float]] = {}
    node_objs: dict[int, dict] = {}
    way_objs: dict[int, dict] = {}
    rel_objs: dict[int, dict] = {}

    building_ways = []
    building_relations = []
    highway_ways = []
    green_ways = []
    water_ways = []
    named_features = []
    all_lats = []
    all_lons = []

    for el in elements:
        etype = el.get("type")
        if etype == "node":
            nodes[el["id"]] = (el["lat"], el["lon"])
            node_objs[el["id"]] = el
            if "name" in el.get("tags", {}):
                named_features.append(el)
        elif etype == "way":
            way_objs[el["id"]] = el
        elif etype == "relation":
            rel_objs[el["id"]] = el

    for el in way_objs.values():
        tags = el.get("tags", {})
        c = centroid_of_way(el, nodes)
        if c:
            all_lats.append(c[0])
            all_lons.append(c[1])
        if "building" in tags:
            building_ways.append(el)
        if "highway" in tags:
            highway_ways.append(el)
        if tags.get("leisure") in ("park", "pitch", "garden", "track", "stadium", "playground") or tags.get("landuse") in ("grass", "meadow", "forest", "recreation_ground", "orchard"):
            green_ways.append(el)
        if "waterway" in tags or tags.get("natural") == "water":
            water_ways.append(el)
        if "name" in tags:
            named_features.append(el)

    for el in rel_objs.values():
        tags = el.get("tags", {})
        if "building" in tags:
            building_relations.append(el)
        if "name" in tags:
            named_features.append(el)

    landmarks = []
    matched_count = 0
    for item in MASTER_CATALOG:
        ref = item.get("osmRef")
        lat, lon = item["fallback"]
        osm_matched = False
        osm_name = None

        if ref:
            rtype, rid_str = ref.split("/", 1)
            rid = int(rid_str)
            if rtype == "way" and rid in way_objs:
                c = centroid_of_way(way_objs[rid], nodes)
                if c:
                    lat, lon = c
                    osm_matched = True
                    osm_name = way_objs[rid].get("tags", {}).get("name")
            elif rtype == "relation" and rid in rel_objs:
                c = centroid_of_relation(rel_objs[rid], way_objs, nodes)
                if c:
                    lat, lon = c
                    osm_matched = True
                    osm_name = rel_objs[rid].get("tags", {}).get("name")
            elif rtype == "node" and rid in node_objs:
                lat, lon = node_objs[rid]["lat"], node_objs[rid]["lon"]
                osm_matched = True
                osm_name = node_objs[rid].get("tags", {}).get("name")

        if osm_matched:
            matched_count += 1

        lx, lz, by = latlon_to_local(lat, lon)
        landmarks.append(
            {
                "id": item["id"],
                "name": item["name"],
                "shortName": item["shortName"],
                "category": item["category"],
                "tier": item["tier"],
                "lat": round(lat, 6),
                "lon": round(lon, 6),
                "localX": lx,
                "localZ": lz,
                "blenderY": by,
                "osmMatched": osm_matched,
                "osmName": osm_name,
                "osmRef": ref if osm_matched else None,
                "description": item["description"],
            }
        )

    highway_counts = Counter(w.get("tags", {}).get("highway", "other") for w in highway_ways)
    named_buildings_count = sum(1 for w in building_ways if "name" in w.get("tags", {})) + sum(
        1 for r in building_relations if "name" in r.get("tags", {})
    )

    # Campus metric extent from the configured bbox
    min_x, _, min_y = latlon_to_local(-7.9578, 112.6085)
    max_x, _, max_y = latlon_to_local(-7.9482, 112.6198)
    width_m = round(abs(max_x - min_x), 1)
    height_m = round(abs(max_y - min_y), 1)

    unique_named_buildings = sorted(
        {
            e["tags"]["name"]
            for e in (building_ways + building_relations)
            if "name" in e.get("tags", {})
        }
    )

    output = {
        "meta": {
            "title": "Keliling UB — Kampus I Universitas Brawijaya, Malang",
            "source": "OpenStreetMap API 0.6 (map.json)",
            "origin": {
                "name": "Lapangan Rektorat / Bundaran UB",
                "lat": ORIGIN_LAT,
                "lon": ORIGIN_LON,
            },
            "coordinates": {
                "scale": "1 unit = 1 meter",
                "threejs": "localX = +East (m), localY = +Up (m), localZ = +South (m)",
                "blender": "x = +East (m), y = +North (m) = -localZ, z = +Up (m)",
            },
            "bbox": {
                "south": -7.9578,
                "west": 112.6085,
                "north": -7.9482,
                "east": 112.6198,
                "width_m": width_m,
                "height_m": height_m,
            },
            "stats": {
                "totalNodes": len(nodes),
                "totalBuildings": len(building_ways) + len(building_relations),
                "buildingWays": len(building_ways),
                "buildingRelations": len(building_relations),
                "namedBuildings": named_buildings_count,
                "totalHighways": len(highway_ways),
                "highwayBreakdown": dict(highway_counts.most_common()),
                "greenAreas": len(green_ways),
                "waterFeatures": len(water_ways),
                "namedFeatures": len(named_features),
                "catalogLandmarks": len(landmarks),
                "osmMatchedLandmarks": matched_count,
            },
        },
        "landmarks": landmarks,
        "osmNamedBuildingsCount": len(unique_named_buildings),
    }

    OUT_PATH.write_text(json.dumps(output, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {OUT_PATH}")
    print(json.dumps(output["meta"]["stats"], indent=2))
    print(f"Campus bbox extent: {width_m} m x {height_m} m")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
