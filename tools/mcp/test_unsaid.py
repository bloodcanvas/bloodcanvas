"""Which statements about a product are found, and which sample data is left alone."""
import unittest

import unsaid


class Unsaid(unittest.TestCase):
    def test_claims_about_the_product_are_found_once(self):
        pages = {"首页": ["CSV 转图表 v1.4.2 · MIT 许可证", "brew install csvplot", "安装包体积 4.2 MB", "38 ms 启动", "超过 10,000+ 团队选择", "SOC 2 Type II 认证", "免费开始使用",
                         "单场最长支持 4 小时", "¥29/月", "客户真实反馈", "hello@csvplot.dev", "name@company.com"], "文档": ["当前版本 v1.4.2", "快速开始"]}
        found = unsaid.claims(pages, "给我的命令行工具做个网页")
        self.assertEqual(sorted(kind for kind, _, _ in found), sorted(["版本", "许可", "安装命令", "效果", "效果", "用户数", "认证", "额度和上限", "价格", "评价", "联系方式"]))
        self.assertIn("v1.4.2", unsaid.told(found))
        self.assertEqual(unsaid.told([]), "")

    def test_a_service_phone_is_found_on_any_page(self):
        pages = {"物流详情": ["顺丰速运客服", "400-811-1111"], "提醒": ["客服电话 400 811 1111", "取件人 138-5772-9041", "站点 0571-88241900", "单号 4008111111234"],
                 "我的": ["客服：0571-88241900", "客服邮箱：hi@parcel.cn", "人工客服 95338"]}
        found = [said for _, said, _ in unsaid.claims(pages, "做一个查快递的手机 App")]
        self.assertEqual(found, ["400-811-1111", "客服：0571-88241900", "客服邮箱：hi@parcel.cn", "人工客服 95338"])
        self.assertEqual(unsaid.claims({"提醒": ["客服电话 400-811-1111"]}, "客服电话写 4008111111"), [])
        self.assertEqual([k for k, _, _ in unsaid.claims({"首页": ["免费注册", "hi@parcel.cn"], "帮助": ["客服邮箱：hi@parcel.cn"]}, "")], ["联系方式"])

    def test_a_name_that_nobody_gave_is_listed_first(self):
        pages = {"首页": ["云信通 SMS", "上海像素云科技有限公司", "¥29/月"], "密钥": ["云信通 SMS"]}
        self.assertEqual([said for _, said, _ in unsaid.claims(pages, "短信 API 的控制台", "云信通 SMS")], ["云信通 SMS", "上海像素云科技有限公司", "¥29/月"])
        self.assertEqual([said for _, said, _ in unsaid.claims(pages, "云信通sms 的控制台，公司是上海像素云科技有限公司", "云信通 SMS")], ["¥29/月"])
        self.assertEqual(unsaid.claims({"首页": ["记账"]}, "记账 App", "小账本"), [])  # It is on no page.
        self.assertIn("产品名「云信通 SMS」", unsaid.told(unsaid.claims(pages, "", "云信通 SMS")))

    def test_what_the_request_says_is_not_listed(self):
        self.assertEqual(unsaid.claims({"首页": ["npm install -g csvplot", "v2.0.1", "当前版本 2.0.1", "快速开始"]}, "装法是 npm install -g csvplot，现在 v2.0.1"), [])

    def test_sample_data_is_left_alone(self):
        pages = {"用量": ["本月 68,420 次", "成功率 99.9%", "平均耗时 142 ms", "节省 14.8 GB", "¥99", "INV-202612", "2 分钟前"], "账单": ["合计 ¥356.00", "4 人平摊", "水费 ¥120", "¥60.00 / 人", "最长 12 天", "lin@studio.cn"]}
        self.assertEqual(unsaid.claims(pages, "图片压缩 API 的控制台"), [])


if __name__ == "__main__":
    unittest.main()
