from __future__ import annotations

import argparse
from pathlib import Path

from elysian_item_forge.models import CustomItem, ItemPack
from elysian_item_forge.project import save_item_pack


def item(
    key: str,
    source_type_id: int,
    target_type_id: int,
    native_icon_id: int,
    name: str,
    description: str,
    price: float,
    dogma: dict[int, float],
    *,
    required_skills: dict[int, int] | None = None,
    field_overrides: dict[str, float] | None = None,
    quantity: int = 100_000,
) -> CustomItem:
    message_offset = (target_type_id - 340_000) * 2
    return CustomItem(
        item_id=f"elysian-bad-decisions-{key}",
        source_type_id=source_type_id,
        target_type_id=target_type_id,
        native_icon_id=native_icon_id,
        name_message_id=2_000_000 + message_offset,
        description_message_id=2_000_001 + message_offset,
        name=name,
        description=description,
        market_seed_price=price,
        market_seed_quantity=quantity,
        presentation_type_id=source_type_id,
        dogma_overrides=dogma,
        required_skills=required_skills or {},
        field_overrides=field_overrides or {},
    )


def build_pack() -> ItemPack:
    pack = ItemPack(
        project_id="elysian-bad-decisions-v1",
        name="Elysian Bad Decisions Department",
        notes=(
            "Eight deliberately excessive but schema-compatible clones: two "
            "low-slot modules, three mid-slot modules, two high-slot modules, "
            "and one renderable ship. Existing effects and assets are reused."
        ),
    )
    pack.items = [
        item(
            "scrambler",
            447,
            340_000,
            21_060,
            "Elysian Warp Scrambler",
            (
                'Built after an Elysian engineer misunderstood "point of no '
                'return" as a product requirement. It does not prevent warp so '
                "much as serve spacetime a Polaris-stamped eviction notice and "
                "repossess the target's legal right to leave.<br><br>Requires "
                "Polaris V because levels I-IV merely teach you to type "
                '"gf" while overheating. At 420 km with scramble strength 69, '
                "activation may cause emergency cynos, diplomatic incidents, "
                'and an immediate outbreak of "BULLSHIT" in Local.<br><br>'
                "CONCORD safety classification: <b>absolutely fucking not</b>."
            ),
            69_420_000.0,
            {54: 420_000.0, 105: 69.0},
            required_skills={9955: 5},
        ),
        item(
            "damage-control",
            2046,
            340_001,
            77,
            "Elysian Fuck Around / Find Out Control",
            (
                "A low-slot compliance department with two operating modes: "
                "fuck around, and a nearly indestructible hull helping everyone "
                "else find out. Its emergency procedure is to deny the damage, "
                "deny the logs, and ask whether the incoming volley has filed "
                "the correct form.<br><br>Legal insists this is still a Damage "
                "Control. Engineering insists Legal should stand closer."
            ),
            4_200_000.0,
            {
                50: 1.0,
                267: 0.50,
                268: 0.50,
                269: 0.50,
                270: 0.50,
                271: 0.50,
                272: 0.50,
                273: 0.50,
                274: 0.50,
                974: 0.01,
                975: 0.01,
                976: 0.01,
                977: 0.01,
            },
        ),
        item(
            "gyro",
            520,
            340_002,
            26_452,
            "Elysian Dakka Has No Safe Word",
            (
                "The Republic Fleet asked for a tasteful gyrostabilizer. "
                "Elysian procurement heard only the word 'more'. Damage goes "
                "up, cycle time goes down, and the ammunition accountant "
                "quietly walks into the sea.<br><br>If the barrel is glowing, "
                "that is not heat damage. That is applause."
            ),
            6_900_000.0,
            {50: 1.0, 64: 2.0, 204: 0.50},
        ),
        item(
            "cap-battery",
            23_803,
            340_003,
            89,
            "Elysian Emotional Support Capacitor",
            (
                "A medium-slot battery trained to say, 'You are valid, you are "
                "charged, and that Bhaalgorn cannot define you.' Adds 6,900 GJ "
                "of aggressively supportive capacitance and responds to "
                "neutralizers by establishing boundaries.<br><br>Not a "
                "substitute for therapy. Considerably easier to fit than one."
            ),
            42_000_000.0,
            {30: 10.0, 50: 5.0, 67: 6_900.0, 2267: -69.0},
        ),
        item(
            "webifier",
            526,
            340_004,
            1_284,
            "Elysian Consent Is Not In Optimal",
            (
                "A 420 km stasis web for pilots who believe personal space is "
                "an obstacle invented by kiters. Reduces the target's maximum "
                "velocity by ninety percent and their faith in overview "
                "settings by considerably more.<br><br>The target did not click "
                "Accept. The module has logged this as a networking issue."
            ),
            69_000_000.0,
            {6: 1.0, 20: -90.0, 30: 1.0, 50: 5.0, 54: 420_000.0},
        ),
        item(
            "neutralizer",
            12_269,
            340_005,
            1_283,
            "Elysian Unsubscribe From Electricity",
            (
                "Delivers a one-click cancellation request to 6,969 GJ of the "
                "target's capacitor from up to 420 km away. No retention offer, "
                "no exit survey, no little box asking why you left.<br><br>Your "
                "opponent's active tank will continue shortly after the heat "
                "death of the universe."
            ),
            420_690_000.0,
            {
                6: 69.0,
                30: 100.0,
                50: 10.0,
                54: 420_000.0,
                73: 5_000.0,
                97: 6_969.0,
            },
        ),
        item(
            "smartbomb",
            3_993,
            340_006,
            112,
            "Elysian Delete Local",
            (
                "A high-slot moderation tool with a 69 km radius and a 4,200 "
                "point electromagnetic timeout. Removes drones, tackle, "
                "decorative confidence, and occasionally the person who "
                "activated it.<br><br>Command syntax: press F1, discover "
                "consequences, blame overview lag."
            ),
            69_420_000.0,
            {
                6: 69.0,
                30: 100.0,
                50: 10.0,
                73: 5_000.0,
                99: 69_000.0,
                114: 4_200.0,
            },
        ),
        item(
            "gnosis",
            3_756,
            340_007,
            25_311,
            "Elysian Flying HR Violation",
            (
                "A Gnosis variant assembled from eight high slots, eight medium "
                "slots, eight low slots, several unanswered ethics complaints, "
                "and one expense report reading simply 'nice'. It locks to "
                "420 km, carries enough capacitor to make the Emotional Support "
                "Battery feel insecure, and warps at 6.9 AU/s.<br><br>Human "
                "Resources has classified the hull itself as a hostile work "
                "environment. Human Resources is now in the drone bay."
            ),
            6_942_000_000.0,
            {
                9: 69_000.0,
                11: 6_900.0,
                12: 8.0,
                13: 8.0,
                14: 8.0,
                37: 420.0,
                48: 690.0,
                76: 420_000.0,
                101: 8.0,
                102: 8.0,
                192: 12.0,
                263: 69_000.0,
                265: 69_000.0,
                283: 69_420_000.0,
                482: 6_900.0,
                564: 690.0,
                600: 6.9,
                1271: 69_420.0,
            },
            field_overrides={"capacity": 69_420_000.0},
            quantity=420,
        ),
    ]
    return pack


def main() -> int:
    default_output = (
        Path(__file__).resolve().parents[1]
        / "projects"
        / "elysian-bad-decisions.elysianitempack"
    )
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=default_output)
    arguments = parser.parse_args()
    output = save_item_pack(build_pack(), arguments.output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
