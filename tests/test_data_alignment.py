import unittest

from pala.data import parse_ensemble


class AlignmentTests(unittest.TestCase):
    def test_members_are_matched_by_name_not_position(self):
        # temperature has the control run plus members 01 and 02; cloud_cover has NO control column.
        # Position-based pairing would put member 01's temperature with member 02's cloud cover.
        h = {
            "temperature_2m": [10.0], "temperature_2m_member01": [11.0], "temperature_2m_member02": [12.0],
            "dew_point_2m": [0.0], "dew_point_2m_member01": [1.0], "dew_point_2m_member02": [2.0],
            "cloud_cover_member01": [21.0], "cloud_cover_member02": [22.0],
            "wind_speed_10m": [5.0], "wind_speed_10m_member01": [6.0], "wind_speed_10m_member02": [7.0],
        }
        fc = parse_ensemble({"hourly": h}, slice(0, 1), 0.0, "t")
        self.assertEqual(len(fc.members), 2)                        # control dropped: no cloud for it
        first, second = fc.members[0][0], fc.members[1][0]
        self.assertEqual((first.temp_c, first.cloud_pct), (11.0, 21.0))
        self.assertEqual((second.temp_c, second.cloud_pct), (12.0, 22.0))

    def test_all_columns_present_keeps_control_and_members(self):
        h = {}
        for var in ("temperature_2m", "dew_point_2m", "cloud_cover", "wind_speed_10m"):
            h[var] = [1.0]
            h[var + "_member01"] = [2.0]
        fc = parse_ensemble({"hourly": h}, slice(0, 1), 0.0, "t")
        self.assertEqual(len(fc.members), 2)


if __name__ == "__main__":
    unittest.main()
