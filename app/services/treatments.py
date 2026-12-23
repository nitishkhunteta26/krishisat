"""Treatment guidance for the pest/disease threats we model.

IMPORTANT — how this is meant to be used
----------------------------------------
The risk model reads weather and canopy signals; it does NOT see the insect or
the lesion. So every entry here leads with a **threshold** (the ETL — economic
threshold level) that a farmer must confirm by walking the field. Chemicals are
listed last, after cultural and biological options, which is both the ICAR /
state package-of-practices order and the only honest one: spraying on a forecast
alone breeds resistance, kills natural enemies and costs money for nothing.

Doses are the commonly recommended rates for the crop-pest pair, given per ACRE
with the spray volume, plus the pre-harvest interval (PHI) in days, because
ignoring PHI is what puts residue above MRL and gets a consignment rejected.

In India only a CIB&RC-registered label claim for that specific crop-pest
combination may legally be used, and registrations change. These entries are
therefore INDICATIVE: the product label on the pack is the authority, and the
local KVK / agriculture officer knows the district's resistance situation and
any state advisory. That caveat travels with the payload (see `DISCLAIMER`), it
is not just in this docstring.
"""

from __future__ import annotations

from typing import Any, Optional

DISCLAIMER = (
    "Indicative guidance only. Confirm the pest/disease by scouting before you "
    "spray, use only products registered (CIB&RC) for this crop-pest "
    "combination, follow the dose and pre-harvest interval on the product "
    "label, and check with your local KVK / agriculture officer. Wear gloves "
    "and a mask, never spray against the wind, and keep people and animals out "
    "of the field until the spray has dried."
)

# key = (crop, threat_key). Doses are per acre unless stated.
_TREATMENTS: dict[tuple[str, str], dict[str, Any]] = {
    ("wheat", "rust"): {
        "threshold": "Spray when you first see orange-brown pustules on leaves, "
                     "or about 5-10% leaf area affected on the upper leaves.",
        "cultural": ["Sow resistant varieties next season and avoid very late sowing.",
                     "Avoid excess nitrogen, which softens the canopy and favours rust.",
                     "Remove volunteer wheat plants that carry the fungus between seasons."],
        "biological": [],
        "chemical": [
            {"product": "Propiconazole 25% EC", "dose": "200 ml/acre",
             "water": "200 L/acre", "phi_days": 35,
             "note": "Repeat after 15 days if the disease keeps spreading."},
            {"product": "Tebuconazole 25.9% EC", "dose": "200 ml/acre",
             "water": "200 L/acre", "phi_days": 35,
             "note": "Alternate with a different group to slow resistance."},
        ],
    },
    ("wheat", "aphid"): {
        "threshold": "Only spray above the ETL — about 5 aphids per tiller, or "
                     "10 per ear head. Below that the natural enemies will cope.",
        "cultural": ["Check leaf undersides and ear heads weekly from tillering."],
        "biological": ["Ladybird beetles and syrphid flies usually control light "
                       "infestations — do not spray if you can see them working.",
                       "Neem oil 1500 ppm @ 1 L/acre for light infestations."],
        "chemical": [
            {"product": "Imidacloprid 17.8% SL", "dose": "40-50 ml/acre",
             "water": "200 L/acre", "phi_days": 40, "note": "One spray is usually enough."},
            {"product": "Thiamethoxam 25% WG", "dose": "20 g/acre",
             "water": "200 L/acre", "phi_days": 40, "note": "Do not repeat the same group."},
        ],
    },
    ("rice", "blast"): {
        "threshold": "Treat when leaf blast lesions appear on ~5% of leaves, or "
                     "as a protective spray at booting if neck blast hit this "
                     "field before.",
        "cultural": ["Split the nitrogen dose — heavy single doses invite blast.",
                     "Keep a thin film of water; avoid letting the field dry out.",
                     "Burn or bury infected stubble after harvest."],
        "biological": ["Pseudomonas fluorescens 2% @ 1 kg/acre as a preventive spray."],
        "chemical": [
            {"product": "Tricyclazole 75% WP", "dose": "120 g/acre",
             "water": "200 L/acre", "phi_days": 30,
             "note": "The standard blast material; spray at first symptoms and again at booting."},
            {"product": "Isoprothiolane 40% EC", "dose": "300 ml/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Alternative mode of action."},
        ],
    },
    ("rice", "bph"): {
        "threshold": "ETL is about 10 hoppers per rice clump - 5 if spiders and other "
                     "predators are present. Part the canopy and look at the "
                     "base of the plants — that is where they sit.",
        "cultural": ["Drain the field for 3-4 days — this alone knocks the population back.",
                     "Leave 30 cm alleys every 2-3 m so spray reaches the plant base.",
                     "Stop further nitrogen; lush crops build hopper numbers."],
        "biological": ["Spiders and mirid bugs are the main natural control — protect them."],
        "chemical": [
            {"product": "Pymetrozine 50% WG", "dose": "120 g/acre",
             "water": "200 L/acre", "phi_days": 30,
             "note": "Direct the spray at the base of the plants, not the top canopy."},
            {"product": "Dinotefuran 20% SG", "dose": "60 g/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Fast knockdown."},
            {"product": "Buprofezin 25% SC", "dose": "320 ml/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Works on nymphs, not adults."},
        ],
        "avoid": "Do NOT use synthetic pyrethroids — they kill the predators and "
                 "cause hopper resurgence, making the outbreak worse.",
    },
    ("cotton", "pbw"): {
        "threshold": "Set pheromone traps: act at 8 moths/trap/night for three "
                     "nights running, or when 10% of flowers are rosetted, or "
                     "5-10% of green bolls show damage.",
        "cultural": ["Uproot and destroy the crop right after the last picking — "
                     "do not carry it over; that is how pink bollworm survives.",
                     "Remove and burn rosetted flowers and damaged bolls.",
                     "Sow on time and avoid extending the crop beyond December."],
        "biological": ["Pheromone traps @ 8/acre for monitoring and mass trapping.",
                       "Trichogramma bactrae release @ 60,000/acre."],
        "chemical": [
            {"product": "Profenofos 50% EC", "dose": "400 ml/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Use at early boll formation."},
            {"product": "Emamectin benzoate 5% SG", "dose": "88 g/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Good on larvae inside bolls."},
            {"product": "Thiodicarb 75% WP", "dose": "250 g/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Rotate groups between sprays."},
        ],
    },
    ("cotton", "whitefly"): {
        "threshold": "ETL is 6-8 adults per leaf on the upper leaves, counted in "
                     "the early morning when they are sluggish.",
        "cultural": ["Remove weed hosts (congress grass, datura) from the bunds.",
                     "Avoid excess nitrogen and close spacing."],
        "biological": ["Yellow sticky traps @ 10/acre.",
                       "Neem oil 1500 ppm @ 1 L/acre for early build-up.",
                       "Verticillium lecanii @ 1 kg/acre in humid weather."],
        "chemical": [
            {"product": "Diafenthiuron 50% WP", "dose": "240 g/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Covers adults and nymphs."},
            {"product": "Flonicamid 50% WG", "dose": "60 g/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Selective, safer on natural enemies."},
            {"product": "Spiromesifen 22.9% SC", "dose": "200 ml/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Strong on nymphs."},
        ],
        "avoid": "Do NOT repeat synthetic pyrethroids — they trigger whitefly "
                 "resurgence and resistance builds fast.",
    },
    ("maize", "faw"): {
        "threshold": "Act at 5% damaged whorls in early crop, or 10-20% later. "
                     "Look for window-pane leaf damage and moist sawdust-like "
                     "frass in the whorl.",
        "cultural": ["Hand-pick and crush egg masses and grown larvae — very "
                     "effective on small plots.",
                     "Apply dry sand + lime in the whorl of attacked plants.",
                     "Deep summer ploughing and timely, uniform sowing."],
        "biological": ["Pheromone traps @ 5/acre; light traps for mass trapping.",
                       "Trichogramma pretiosum @ 20,000/acre.",
                       "Metarhizium rileyi @ 1 kg/acre in humid weather."],
        "chemical": [
            {"product": "Emamectin benzoate 5% SG", "dose": "80 g/acre",
             "water": "200 L/acre", "phi_days": 21,
             "note": "Direct the spray INTO the whorl — that is where the larva hides."},
            {"product": "Chlorantraniliprole 18.5% SC", "dose": "60 ml/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Long persistence."},
            {"product": "Spinetoram 11.7% SC", "dose": "100 ml/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Rotate with a different group."},
        ],
    },
    ("maize", "mlb"): {
        "threshold": "Spray when long grey-brown lesions appear on the lower "
                     "leaves and the weather stays humid.",
        "cultural": ["Rotate away from maize for a season; bury infected residue.",
                     "Improve drainage and avoid dense planting."],
        "biological": [],
        "chemical": [
            {"product": "Mancozeb 75% WP", "dose": "800 g/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Protective; repeat after 10-12 days."},
            {"product": "Propiconazole 25% EC", "dose": "200 ml/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Curative if disease has started."},
        ],
    },
    ("soybean", "rust"): {
        "threshold": "Spray at the first tan-brown pustules on lower leaves, "
                     "usually from flowering onward in humid weather.",
        "cultural": ["Grow tolerant varieties; avoid dense canopy.",
                     "Destroy volunteer soybean and alternate hosts."],
        "biological": [],
        "chemical": [
            {"product": "Hexaconazole 5% EC", "dose": "400 ml/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Repeat after 15 days if needed."},
            {"product": "Propiconazole 25% EC", "dose": "200 ml/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Alternate the group."},
        ],
    },
    ("soybean", "girdle"): {
        "threshold": "Act when 5-10% of plants show girdled/drooping shoots, or "
                     "at 3-4 semilooper larvae per metre of row.",
        "cultural": ["Clip and destroy girdled shoots below the ring — this "
                     "removes the grub inside.",
                     "Deep ploughing after harvest to expose pupae."],
        "biological": ["Bacillus thuringiensis kurstaki @ 400 g/acre for semilooper."],
        "chemical": [
            {"product": "Thiamethoxam 12.6% + Lambda-cyhalothrin 9.5% ZC",
             "dose": "50 ml/acre", "water": "200 L/acre", "phi_days": 21,
             "note": "Covers girdle beetle adults."},
            {"product": "Indoxacarb 15.8% EC", "dose": "133 ml/acre",
             "water": "200 L/acre", "phi_days": 21, "note": "Good on semilooper larvae."},
        ],
    },
    ("onion", "thrips"): {
        "threshold": "ETL is about 30 thrips per plant. Look deep in the leaf "
                     "axils — silvery streaks on leaves are the first sign.",
        "cultural": ["Irrigate adequately; thrips explode in dry, hot spells.",
                     "Intercrop with maize/sorghum as a barrier."],
        "biological": ["Blue sticky traps @ 10/acre.",
                       "Neem oil 1500 ppm @ 1 L/acre in early build-up."],
        "chemical": [
            {"product": "Fipronil 5% SC", "dose": "400 ml/acre",
             "water": "200 L/acre", "phi_days": 30,
             "note": "ALWAYS add a sticker/spreader — onion leaves are waxy and "
                     "spray rolls off without it."},
            {"product": "Spinosad 45% SC", "dose": "60-75 ml/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Softer on natural enemies."},
        ],
    },
    ("onion", "purple_blotch"): {
        "threshold": "Spray at the first small white specks turning into purple "
                     "lesions with yellow halos, especially after rain or dew.",
        "cultural": ["Rotate with a non-allium crop; avoid overhead irrigation late in the day.",
                     "Remove and destroy infected leaves and cull piles."],
        "biological": [],
        "chemical": [
            {"product": "Mancozeb 75% WP", "dose": "600-800 g/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Protective; repeat every 10-12 days."},
            {"product": "Difenoconazole 25% EC", "dose": "100 ml/acre",
             "water": "200 L/acre", "phi_days": 30, "note": "Curative once lesions appear."},
        ],
        "avoid": "Every onion spray needs a sticker/spreader, otherwise it runs "
                 "straight off the waxy leaf.",
    },
    ("sugarcane", "borer"): {
        "threshold": "Act at 10-15% dead hearts. Pull a dead heart — it comes "
                     "out easily and smells foul.",
        "cultural": ["Trash mulching between rows cuts early-shoot borer sharply.",
                     "Earth up and irrigate frequently in the first 3 months.",
                     "Remove and destroy dead hearts weekly."],
        "biological": ["Trichogramma chilonis @ 20,000/acre, 6 releases at 10-day intervals."],
        "chemical": [
            {"product": "Chlorantraniliprole 18.5% SC", "dose": "150 ml/acre",
             "water": "200 L/acre", "phi_days": 40,
             "note": "Spray at the base of the shoots, followed by light irrigation."},
            {"product": "Fipronil 0.3% GR", "dose": "10 kg/acre", "water": "soil application",
             "phi_days": 60, "note": "Apply near the root zone and earth up."},
        ],
    },
    ("sugarcane", "red_rot"): {
        "threshold": "No spray cures red rot. Act the moment you see drying "
                     "third/fourth leaves and split canes showing red patches "
                     "with white cross-bands, and a sour smell.",
        "cultural": ["Uproot and BURN affected clumps with the root and soil — do not compost.",
                     "Replant only with resistant varieties; never take setts from an affected field.",
                     "Improve drainage; the disease spreads in waterlogged patches.",
                     "Rotate out of sugarcane for at least one season."],
        "biological": ["Trichoderma viride @ 2 kg/acre with FYM at planting."],
        "chemical": [
            {"product": "Carbendazim 50% WP (sett treatment only)", "dose": "0.1% dip (1 g/L)",
             "water": "dip setts 15 minutes", "phi_days": None,
             "note": "Preventive sett treatment before planting. There is no "
                     "effective foliar cure for a standing infected crop."},
        ],
    },
    # Generic fallback for crops we do not model individually.
    ("unknown", "fungal"): {
        "threshold": "Confirm the disease first — look for spots, lesions or "
                     "powdery growth on leaves — before spraying anything.",
        "cultural": ["Improve airflow and drainage; avoid evening irrigation.",
                     "Remove and destroy affected leaves and crop residue."],
        "biological": ["Trichoderma / Pseudomonas based biofungicides as a preventive."],
        "chemical": [
            {"product": "Mancozeb 75% WP (broad-spectrum protectant)", "dose": "600-800 g/acre",
             "water": "200 L/acre", "phi_days": 30,
             "note": "Identify the disease with your KVK before choosing a "
                     "specific systemic fungicide."},
        ],
    },
    ("unknown", "chewing"): {
        "threshold": "Confirm which pest it is and whether it has crossed the "
                     "economic threshold for your crop before spraying.",
        "cultural": ["Hand-pick larvae and egg masses on small plots.",
                     "Keep bunds weed-free; many pests carry over on weeds."],
        "biological": ["Pheromone and light traps for monitoring.",
                       "Neem oil 1500 ppm @ 1 L/acre for early infestations."],
        "chemical": [
            {"product": "Consult your KVK for a registered product", "dose": "as per label",
             "water": "200 L/acre", "phi_days": None,
             "note": "Insecticide choice depends on the exact pest and crop; an "
                     "off-label product is both ineffective and illegal."},
        ],
    },
}


def for_threat(crop: str, threat_key: str) -> Optional[dict[str, Any]]:
    """Treatment guidance for a crop-threat pair, or a generic fallback."""
    crop = (crop or "unknown").lower()
    hit = _TREATMENTS.get((crop, threat_key))
    if hit is None:
        # Fall back to the generic entry matching the threat kind.
        generic = "fungal" if threat_key in {
            "rust", "blast", "mlb", "purple_blotch", "red_rot", "fungal"} else "chewing"
        hit = _TREATMENTS.get(("unknown", generic))
    if hit is None:
        return None
    return {
        "threshold": hit["threshold"],
        "cultural": list(hit.get("cultural", [])),
        "biological": list(hit.get("biological", [])),
        "chemical": [dict(c) for c in hit.get("chemical", [])],
        "avoid": hit.get("avoid"),
        "disclaimer": DISCLAIMER,
    }
