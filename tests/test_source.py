import json
import unittest
from decimal import Decimal

from eesti_property_value.contracts import BANDS, DISTRICTS, QUARTERS, DataError, Observation, Quarter
from eesti_property_value.source import parse_response, requests_plan

P1, P2 = "201801-201803", "201804-201806"

VALUE_KEYS = (
    "hindHalve", "hindKeskm", "hindMaks", "hindMed", "hindMin", "pindala",
    "pindalaKeskm", "summa", "summaMaks", "summaMin", "yhikuHindHalve",
    "yhikuHindKeskm", "yhikuHindMaks", "yhikuHindMed", "yhikuHindMin",
)


def make_row(district="0176", label="10-29,99", period=P1, arv=10, peidetud=False,
             med="2000.00", mean="2100.50", sd="300.25"):
    row = {
        "arv": arv, "geoKood": district, "nimi": label, "peidetud": peidetud,
        "periood": period, "hindHalve": "20000.00", "hindKeskm": "160000.00",
        "hindMaks": "300000.00", "hindMed": "150000.00", "hindMin": "100000.00",
        "pindala": "1000.00", "pindalaKeskm": "50.00", "summa": "1600000.00",
        "summaMaks": "300000.00", "summaMin": "100000.00", "yhikuHindHalve": sd,
        "yhikuHindKeskm": mean, "yhikuHindMaks": "5000.00", "yhikuHindMed": med,
        "yhikuHindMin": "1000.00",
    }
    if arv == 0 or peidetud:
        for key in VALUE_KEYS:
            row[key] = None
    return row


def make_params(ov="0176", periods=P1):
    return {
        "statistikaLiik": "korteriomand", "aastast": "2018", "kuust": "1",
        "aastani": "2018", "kuuni": "3", "perioodid": periods, "mkKood": "0037",
        "ovKood": ov, "asumKood": "", "piirkondId": "0", "tehinguLiik": "",
        "loikeAlt": "0", "loikeYlevalt": "0", "grupeeri": "false",
    }


def base_rows():
    return [make_row(label=band.label) for band in BANDS] + [make_row(label="KOKKU", arv=50)]


class RequestsPlanTest(unittest.TestCase):
    def test_plan(self):
        plan = requests_plan()
        self.assertEqual(len(plan), 3)
        chunks = (QUARTERS[:12], QUARTERS[12:24], QUARTERS[24:])
        self.assertEqual([len(chunk) for chunk in chunks], [12, 12, 8])
        for params, chunk in zip(plan, chunks):
            first, last = chunk[0], chunk[-1]
            self.assertEqual(params, {
                "statistikaLiik": "korteriomand",
                "aastast": str(first.year),
                "kuust": str((first.number - 1) * 3 + 1),
                "aastani": str(last.year),
                "kuuni": str(last.number * 3),
                "perioodid": ",".join(q.source_period for q in chunk),
                "mkKood": "0037",
                "ovKood": ",".join(DISTRICTS),
                "asumKood": "", "piirkondId": "0", "tehinguLiik": "",
                "loikeAlt": "0", "loikeYlevalt": "0", "grupeeri": "false",
            })
            self.assertTrue(all(isinstance(value, str) for value in params.values()))


class ParseResponseValidTest(unittest.TestCase):
    def test_all_four_statuses(self):
        params = make_params(ov="0176,0298", periods=f"{P1},{P2}")
        rows = [make_row(label=band.label) for band in BANDS]
        rows.append(make_row(label="KOKKU", arv=50))
        rows.append(make_row(label=BANDS[0].label, period=P2, arv=7, peidetud=True))
        rows.append(make_row(label=BANDS[1].label, period=P2, arv=0))
        rows.append(make_row(label="KOKKU", period=P2, arv=7))
        raw = json.dumps(rows).encode()

        got = parse_response(raw, params)

        expected = []
        for district in ("0176", "0298"):
            for band in BANDS:
                for period in (P1, P2):
                    quarter = Quarter(2018, 1 if period == P1 else 2)
                    if district == "0176" and period == P1:
                        expected.append(Observation(district, band, quarter, "available", 10,
                                                    Decimal("2000.00"), Decimal("2100.50"), Decimal("300.25")))
                    elif district == "0176" and period == P2 and band is BANDS[0]:
                        expected.append(Observation(district, band, quarter, "suppressed", 7, None, None, None))
                    elif district == "0176" and period == P2 and band is BANDS[1]:
                        expected.append(Observation(district, band, quarter, "no_transactions", 0, None, None, None))
                    else:
                        expected.append(Observation(district, band, quarter, "missing", None, None, None, None))
        self.assertEqual(got, expected)


class ParseResponseRejectTest(unittest.TestCase):
    def test_rejections(self):
        def dumped(mutate):
            rows = [dict(row) for row in base_rows()]
            mutate(rows)
            return json.dumps(rows).encode()

        first_row = json.dumps(base_rows()[0])
        cases = [
            ("invalid_json", b"{not json"),
            ("not_a_list", b'{"arv": 1}'),
            ("duplicate_key", ("[" + first_row[:-1] + ', "arv": 10]').encode()),
            ("missing_key", dumped(lambda rows: rows[0].pop("summa"))),
            ("extra_key", dumped(lambda rows: rows[0].update(lisa=1))),
            ("arv_bool", dumped(lambda rows: rows[0].update(arv=True))),
            ("arv_float", dumped(lambda rows: rows[0].update(arv=10.0))),
            ("arv_string", dumped(lambda rows: rows[0].update(arv="10"))),
            ("arv_negative", dumped(lambda rows: rows[0].update(arv=-1))),
            ("peidetud_not_bool", dumped(lambda rows: rows[0].update(peidetud="false"))),
            ("money_json_number", dumped(lambda rows: rows[0].update(yhikuHindMed=2000.0))),
            ("money_comma", dumped(lambda rows: rows[0].update(yhikuHindMed="2000,00"))),
            ("money_sign", dumped(lambda rows: rows[0].update(yhikuHindMed="-2000.00"))),
            ("money_exponent", dumped(lambda rows: rows[0].update(yhikuHindMed="2.00e3"))),
            ("money_nan", dumped(lambda rows: rows[0].update(yhikuHindMed=float("nan")))),
            ("geokood_not_string", dumped(lambda rows: rows[0].update(geoKood=176))),
            ("unknown_district", dumped(lambda rows: rows[0].update(geoKood="9999"))),
            ("unknown_band", dumped(lambda rows: rows[0].update(nimi="tundmatu"))),
            ("unknown_period", dumped(lambda rows: rows[0].update(periood="199901-199903"))),
            ("district_not_in_request", dumped(lambda rows: rows[0].update(geoKood="0298"))),
            ("period_not_in_request", dumped(lambda rows: rows[0].update(periood=P2))),
            ("duplicate_segment", dumped(lambda rows: rows.append(dict(rows[0])))),
            ("masked_with_value", dumped(lambda rows: rows[0].update(peidetud=True, yhikuHindMed="2000.00"))),
            ("zero_arv_nonzero_value", dumped(lambda rows: rows[0].update(arv=0, yhikuHindMed="1.00"))),
            ("unmasked_arv_1_to_4", dumped(lambda rows: rows[0].update(arv=3))),
            ("unmasked_missing_median", dumped(lambda rows: rows[0].update(yhikuHindMed=None))),
            ("median_not_positive", dumped(lambda rows: rows[0].update(yhikuHindMed="0.00"))),
            ("mean_not_positive", dumped(lambda rows: rows[0].update(yhikuHindKeskm="0.00"))),
            ("bands_without_kokku", dumped(lambda rows: rows.pop())),
            ("kokku_without_bands", dumped(lambda rows: rows.__delitem__(slice(5)))),
            ("count_mismatch", dumped(lambda rows: rows[-1].update(arv=49))),
        ]
        for name, raw in cases:
            with self.subTest(case=name):
                with self.assertRaises(DataError):
                    parse_response(raw, make_params())


if __name__ == "__main__":
    unittest.main()
