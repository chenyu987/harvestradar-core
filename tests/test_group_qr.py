"""Spotting "join our group" QR codes in OCR text. Run: python -m unittest discover tests"""

import unittest

from harvestradar.group_qr import NO_SENDER, group_qr_leads

AT = "2026-01-28T15:00:00"


class GroupQrTest(unittest.TestCase):
    def test_qr_card(self):
        text = "\n".join([
            "1/28 14:02",
            "小王",
            "群聊：周末徒步交流2群",
            "该二维码7天内(2月4日前)有效，重新进入将更新",
            "Kim",
            "收到",
        ])
        [lead] = group_qr_leads(text, AT)
        self.assertEqual(lead["kind"], "group_qr")
        self.assertEqual(lead["sender"], "小王")
        self.assertEqual(lead["sent_at"], "1/28 14:02")
        self.assertEqual(lead["quote"], "群聊：周末徒步交流2群")
        self.assertEqual((lead["item_type"], lead["dates"], lead["male"], lead["female"]), ("unknown", [], 0, 0))

    def test_invitation_card_and_english(self):
        text = "\n".join([
            "Yesterday 10:02",
            "Lin",
            "邀请你加入群聊「周末徒步交流」，进入可查看详情。",
            "Sam",
            "Group Chat: Weekend Hikes",
            "This QR code is valid for 7 days (before 2/4) and will be updated if you re-enter",
        ])
        leads = group_qr_leads(text, AT)
        self.assertEqual([l["sender"] for l in leads], ["Lin", "Sam"])
        self.assertEqual(leads[0]["sent_at"], "Yesterday 10:02")
        self.assertTrue(leads[1]["quote"].startswith("Group Chat: Weekend Hikes"))

    def test_header_alone_and_noise_under_it(self):
        """2026-12-05: a real card whose small print OCR missed. Its header and a site name under it
        were read; the site name must not become the sender."""
        text = "\n".join([
            "Yesterday 11:29",
            "活动的小王",
            "@所有人 回国的小伙伴感兴趣可以进群",
            "活动的小王",
            "群聊: 周末徒步-4号群",
            "hiking.example",
            "Kim",
            "收到",
        ])
        [lead] = group_qr_leads(text, AT)
        self.assertEqual((lead["sender"], lead["quote"], lead["sent_at"]),
                         ("活动的小王", "群聊: 周末徒步-4号群", "Yesterday 11:29"))
        # the small print read too, a few noise lines further down: still one card, same record
        with_print = text.replace("hiking.example", "hiking.example\n▇▇ ▇\n该二维码7天内(12月11日前)有效，重新进入将更新")
        self.assertEqual(group_qr_leads(with_print, AT), [lead])

    def test_plain_talk_about_groups_is_not_a_card(self):
        text = "大家好\n有没有人拉我进群\n二维码过期了吗\n群里人好多"
        self.assertEqual(group_qr_leads(text, AT), [])

    def test_sender_not_read(self):
        # the line right above the card is a long message: the name was not read, don't take an older line
        text = "Kim\n" + "这周末有人一起去吗，我们准备早上七点出发开车过去" + "\n群聊：周末徒步\n该二维码7天内(2月4日前)有效"
        [lead] = group_qr_leads(text, AT)
        self.assertEqual(lead["sender"], NO_SENDER)
        self.assertEqual(lead["sent_at"], "")

    def test_empty(self):
        self.assertEqual(group_qr_leads("", AT), [])
        self.assertEqual(group_qr_leads("该二维码7天内有效", None)[0]["sender"], NO_SENDER)


if __name__ == "__main__":
    unittest.main()
