"""Statements about the person's own product that nobody gave: they have to check them, so they are told which there are."""
import re

NUMBER = r"\d[\d,.]*"
# Each says something about the product itself, not about the sample records on its pages.
KINDS = (
    ("公司", r"[\w（）()]{2,20}有限(?:责任)?公司"),
    ("版本", r"\bv\d+(?:\.\d+)+\b|版本号?\s*[:：]?\s*v?\d+(?:\.\d+)+"),
    ("许可", r"\b(?:MIT|Apache(?:[- ]2\.0)?|A?GPL(?:v?\d)?|BSD|MPL)\b(?:\s*(?:许可证?|协议|[Ll]icen[sc]e))?"),
    ("认证", r"SOC\s?2(?:\s*Type\s*I+)?|ISO\s?\d{4,5}|HIPAA|GDPR|等保(?:[一二三四]级|\s*\d)?"),
    ("安装命令", r"\b(?:brew|npm|pnpm|yarn|pip3?|pipx|cargo|go|apt(?:-get)?)\s+(?:install|add|i)\s+(?:-\S+\s+)*[\w@./-]+|\bnpx\s+[\w@./-]+|\bcurl\s[^|]*\|\s*(?:ba|z)?sh\b"),
    ("用户数", rf"(?:超过|已有|服务|受到)?\s*{NUMBER}\s*[万千kK]?\s*\+?\s*(?:多)?(?:名|位|家|个)?\s*(?:团队|用户|开发者|企业|公司|客户|teams|users|developers)(?:[^，。；]{{0,8}}(?:选择|使用|信赖|在用))?"),
    ("效果", rf"(?:准确率|识别率|可用性|成功率|耗时|体积|安装包|提速|节省|快)[^，。；|\d]{{0,8}}{NUMBER}\s*(?:%|ms|毫秒|秒|倍|KB|MB|GB)|{NUMBER}\s*(?:%|ms|毫秒|秒|倍|KB|MB)\s*(?:的)?\s*(?:识别)?(?:准确率|可用性|完成|启动|生成|安装)"),
    ("额度和上限", rf"(?:免费|最多|最长|最大|单张|单场|支持|赠送|即送|注册送)[^，。；|\d]{{0,8}}{NUMBER}\s*(?:分钟|小时|次|张|种|GB|MB|QPS)(?:/月|/天)?"
                  rf"|(?:保存|保留|试用)[^，。；|\d]{{0,4}}{NUMBER}\s*(?:天|小时)"),
    ("价格", rf"[¥$€]\s?{NUMBER}\s*(?:/|每|起)\s*(?:月|年|次|千次|席位|month|mo|year)"),
    ("评价", r"(?:客户|用户)(?:真实)?(?:反馈|评价|好评|怎么说|心声)|(?:[Tt]rusted|[Ll]oved) by"),
    # Somebody would call it. A number of a person on a record is sample data.
    ("客服", r"(?<![\d-])[48]00[- ]?\d{3}[- ]?\d{4}(?![\d-])|(?:人工|官方)?客服(?:电话|热线|邮箱)?\s*[:：]?\s*(?:0\d{2,3}[- ]?\d{7,8}|9\d{4}|1\d{10}|[\w.+-]+@[\w-]+\.[\w.]+)(?!\d)"),
    ("联系方式", r"\b(?!name@|you@|your|email@|user@)[\w.+-]+@(?!example|company|domain|email)[\w-]+\.[\w.]+"),
)
# On a page of data these are measured values. On one that presents the product they are promises.
PROMISES = ("用户数", "效果", "评价", "联系方式")


def presents(texts):
    """Whether a page speaks to somebody who does not use the product yet."""
    return any(re.search(r"免费(?:开始|注册|试用|使用)|立即(?:注册|体验|开始|下载|安装)|快速开始|创建.{0,12}账[号户]|[Gg]et started|[Ss]ign up", t) for t in texts)


def claims(pages, need, name=""):
    """[(kind, what it says, page)] of what the request does not say, each once. `pages` is {name: texts}, `name` the product's name in the design."""
    known, found, seen = re.sub(r"\s", "", need).lower(), [], set()
    if name and re.sub(r"\s", "", name).lower() not in known and (where := next((p for p, texts in pages.items() if any(name in t for t in texts)), None)):
        found.append(("产品名", name, where))
    numbers = set(re.findall(r"\d[\d,.]*\d|\d", need))
    for page, texts in pages.items():
        offer = presents(texts)
        for kind, rule in KINDS:
            if kind in PROMISES and not offer:
                continue
            for text in texts:
                for hit in re.finditer(rule, text):
                    said = " ".join(hit[0].split()).strip(" ：:")
                    # The same number in other words is the same claim.
                    given = re.findall(r"\d[\d,.]*\d|\d", said)
                    core = kind, "".join(given) or said.lower()
                    if kind in ("客服", "联系方式"):
                        digits = re.sub(r"\D", "", said)
                        if len(digits) > 4 and digits in re.sub(r"[\s-]", "", need) or any(said in other or other in said for k, other, _ in found if k in ("客服", "联系方式")):
                            continue
                    if core not in seen and not (given and numbers.issuperset(given)) and re.sub(r"\s", "", said).lower() not in known:
                        seen.add(core)
                        found.append((kind, said, page))
    return found


def told(found, most=8):
    """The sentence for the person, or nothing."""
    if not found:
        return ""
    more = f"等 {len(found)} 处" if len(found) > most else ""
    return "这些是 AI 编的，你没有说过，发布前请核对：" + "、".join(f"产品名「{said}」" if kind == "产品名" else said for kind, said, _ in found[:most]) + more + "。"
