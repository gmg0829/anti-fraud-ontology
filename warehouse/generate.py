"""Seeded synthetic anti-fraud warehouse (DuckDB). ALL DATA IS FAKE.

Plants five telecom-fraud typologies plus benign look-alikes:
  T_KF  冒充客服        T_SD 刷单返利        T_SZP 杀猪盘/投资理财
  T_GJF 冒充公检法      T_ZZK 中转卡/跑分
Writes warehouse/antifraud.duckdb and source files under warehouse/sources/.
"""
from __future__ import annotations

import json
import random
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb

SEED = 20261215
AS_OF = datetime(2026, 12, 15, 23, 59, 59)
START = AS_OF - timedelta(days=90)
N_CUSTOMERS = 2000
HERE = Path(__file__).resolve().parent
DB = HERE / "antifraud.duckdb"
SRC = HERE / "sources"

rng = random.Random(SEED)
SURNAMES = "赵钱孙李周吴郑王冯陈褚卫蒋沈韩杨朱秦尤许何吕施张孔曹严华金魏陶姜"
GIVEN = "伟芳娜敏静丽强磊军洋勇艳杰娟涛明超秀霞平刚桂英华玉兰飞鹏宇浩"
CITIES = ["杭州", "上海", "北京", "深圳", "广州", "成都", "武汉", "南京", "西安", "苏州"]
REMOTE_CITIES = ["境外-金边", "境外-马尼拉", "昆明", "南宁", "海口"]
OCCUPATIONS = ["职员", "教师", "学生", "个体工商户", "退休", "工程师", "自由职业", "医生"]


def fake_name():
    return rng.choice(SURNAMES) + rng.choice(GIVEN) + (rng.choice(GIVEN) if rng.random() < .6 else "")


def rand_time(start: datetime, end: datetime) -> datetime:
    return start + timedelta(seconds=rng.randint(0, int((end - start).total_seconds())))


def daytime(d: datetime) -> datetime:
    return d.replace(hour=rng.randint(8, 21), minute=rng.randint(0, 59), second=rng.randint(0, 59))


class W:
    def __init__(self):
        self.customers, self.accounts, self.cards, self.devices = [], [], [], []
        self.merchants, self.txns, self.logins, self.cases = [], [], [], []
        self.watch, self.notes = [], []
        self.tx_seq = self.lg_seq = self.dev_seq = 0
        self.cust_dev = {}

    # --- entity helpers -------------------------------------------------
    def add_customer(self, age=None, occ=None, city=None, register=None, risk="低"):
        cid = f"C{len(self.customers) + 1:05d}"
        age = age or rng.randint(20, 75)
        reg = register or (START - timedelta(days=rng.randint(100, 3000)))
        self.customers.append(dict(
            customer_id=cid, name=fake_name(), id_no_masked=f"3301**********{rng.randint(1000, 9999)}",
            phone=f"1{rng.choice('3578')}{rng.randint(0, 9)}****{rng.randint(1000, 9999)}",
            age=age, gender=rng.choice("男女"), occupation=occ or rng.choice(OCCUPATIONS),
            city=city or rng.choice(CITIES), register_date=reg.date(), risk_level=risk, is_test=False))
        return cid

    def add_account(self, cid, open_dt=None, channel=None):
        aid = f"A{len(self.accounts) + 1:06d}"
        od = open_dt or (START - timedelta(days=rng.randint(100, 3000)))
        self.accounts.append(dict(account_id=aid, customer_id=cid, open_date=od.date(),
                                  account_type=rng.choice(["I类户", "II类户"]),
                                  open_channel=channel or rng.choice(["柜面", "手机银行"]),
                                  status="正常", branch=f"{rng.choice(CITIES)}分行"))
        self.cards.append(dict(card_id=f"K{len(self.cards) + 1:06d}", account_id=aid, customer_id=cid,
                               card_type=rng.choice(["借记卡", "借记卡", "信用卡"]), issue_date=od.date(), status="正常"))
        return aid

    def add_device(self, model=None):
        self.dev_seq += 1
        did = f"D{self.dev_seq:06d}"
        self.devices.append(dict(device_id=did, device_model=model or rng.choice(["iPhone15", "Mate60", "Mi14", "OPPO Reno", "vivo X100"]),
                                 os=rng.choice(["iOS", "Android", "HarmonyOS"]), first_seen=START.date(), is_emulator=False))
        return did

    def device_of(self, cid):
        if cid not in self.cust_dev:
            self.cust_dev[cid] = self.add_device()
        return self.cust_dev[cid]

    def ip(self, city=None):
        return f"10.{rng.randint(0, 255)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"

    def txn(self, t, frm, to, amt, ttype="转账", remark="", device=None, ip=None, cp_name=None, merchant=None, channel="手机银行"):
        self.tx_seq += 1
        self.txns.append(dict(txn_id=f"T{self.tx_seq:08d}", txn_time=t, from_account_id=frm, to_account_id=to,
                              counterparty_name=cp_name or "", amount=round(amt, 2), txn_type=ttype, channel=channel,
                              merchant_id=merchant, device_id=device, ip=ip or self.ip(), remark=remark,
                              is_cross_bank=rng.random() < .3, status="成功"))
        return self.txns[-1]["txn_id"]

    def login(self, t, cid, aid, device, ip_city, remote=False, new_device=False, ip=None, result="成功"):
        self.lg_seq += 1
        self.logins.append(dict(event_id=f"L{self.lg_seq:08d}", customer_id=cid, account_id=aid, device_id=device,
                                ip=ip or self.ip(), ip_city=ip_city, event_time=t, login_type=rng.choice(["密码", "指纹", "短信"]),
                                result=result, is_remote_control=remote, is_new_device=new_device))


EXTERNAL = "EXT"  # counterparty outside our bank: to_account_id like EXT-xxxx


def ext(n=None):
    return f"EXT{n if n is not None else rng.randint(10000, 99999)}"


def build() -> W:
    w = W()
    acct_of = {}
    # merchants
    for i in range(40):
        w.merchants.append(dict(merchant_id=f"M{i + 1:04d}", merchant_name=f"{rng.choice(CITIES)}{rng.choice(['便利店', '超市', '餐饮', '电商', '游戏充值', '数码'])}{i + 1}",
                                mcc=rng.choice(["5411", "5812", "5999", "5816", "5732"]), city=rng.choice(CITIES)))
    # ------------ normal population -------------
    for _ in range(N_CUSTOMERS - 120):
        cid = w.add_customer()
        acct_of[cid] = w.add_account(cid)
    normals = list(acct_of.items())
    # normal activity: salary in, consumption, p2p transfers
    for cid, aid in normals:
        cust = next(c for c in w.customers[-1:] if False) if False else None
        dev = w.device_of(cid)
        city = w.customers[int(cid[1:]) - 1]["city"]
        for m in range(3):
            pay = START + timedelta(days=30 * m + 10)
            w.txn(daytime(pay), ext(1), aid, rng.choice([6000, 8000, 12000, 15000]) + rng.randint(0, 999), "代发工资", "工资", cp_name="某某公司")
        for _ in range(rng.randint(5, 25)):
            t = daytime(rand_time(START, AS_OF))
            w.txn(t, aid, None, rng.uniform(15, 800), "消费", "", dev, merchant=rng.choice(w.merchants)["merchant_id"])
        for _ in range(rng.randint(0, 4)):
            t = daytime(rand_time(START, AS_OF))
            other = rng.choice(normals)[1]
            w.txn(t, aid, other, rng.uniform(50, 3000), "转账", rng.choice(["", "还款", "红包", "生活费"]), dev)
        for _ in range(rng.randint(2, 8)):
            t = daytime(rand_time(START, AS_OF))
            w.login(t, cid, aid, dev, city)
    class _Live(dict):
        def __init__(self, rows, key): self.rows, self.key = rows, key
        def _idx(self): return {r[self.key]: r for r in self.rows}
        def __getitem__(self, k): return self._idx()[k]
        def get(self, k, d=None): return self._idx().get(k, d)
        def __contains__(self, k): return k in self._idx()
    acc_by_id = _Live(w.accounts, "account_id")
    cust_by_id = _Live(w.customers, "customer_id")

    case_seq = [0]

    def case(cid, aid, typ, role, loss, rd, note, status="已结案"):
        case_seq[0] += 1
        w.cases.append(dict(case_id=f"CASE{case_seq[0]:04d}", customer_id=cid, account_id=aid, typology_code=typ,
                            case_role=role, report_date=rd.date(), loss_amount=round(loss, 2), status=status))
        w.notes.append(dict(case_id=f"CASE{case_seq[0]:04d}", closed_date=str(rd.date()), typology_code=typ, note=note))

    # ------------ T_ZZK 中转卡/跑分: 30 mule accounts, newly opened, shared devices/IPs -----
    mule_devs = [w.add_device("Android模拟器") for _ in range(4)]
    for d in w.devices[-4:]:
        d["is_emulator"] = True
    mule_ips = [f"172.16.{i}.{i + 10}" for i in range(4)]
    mules = []
    for i in range(30):
        cid = w.add_customer(age=rng.randint(19, 28), occ=rng.choice(["学生", "自由职业"]), risk="中")
        od = AS_OF - timedelta(days=rng.randint(10, 80))
        aid = w.add_account(cid, od, "手机银行")
        mules.append((cid, aid))
        g = i % 4
        for k in range(rng.randint(3, 8)):
            w.login(rand_time(od, AS_OF), cid, aid, mule_devs[g], rng.choice(REMOTE_CITIES), ip=mule_ips[g], new_device=k == 0)
    # victim money flows through mules: many senders in, out within minutes, night-time
    for cid, aid in mules:
        g = int(aid[1:]) % 4
        od = datetime.combine(acc_by_id[aid]["open_date"], datetime.min.time())
        for _ in range(rng.randint(12, 30)):
            t = rand_time(max(od, AS_OF - timedelta(days=30)), AS_OF)
            t = t.replace(hour=rng.choice([0, 1, 2, 3, 4, 23, 22, 14]))
            amt = rng.choice([5000, 10000, 20000, 30000, 49999, 8888]) + rng.choice([0, 0, rng.randint(1, 99)])
            w.txn(t, ext(), aid, amt, "转账", rng.choice(["", "货款", "还款"]), cp_name=fake_name())
            w.txn(t + timedelta(minutes=rng.randint(2, 40)), aid, ext(), amt * rng.uniform(.97, 1.0), "转账", "", mule_devs[g], mule_ips[g], cp_name=fake_name())
        if rng.random() < .7:
            case(cid, aid, "T_ZZK", "涉案账户", 0, rand_time(AS_OF - timedelta(days=20), AS_OF),
                 f"账户{aid}开户{(AS_OF.date() - acc_by_id[aid]['open_date']).days}天，近30天收到多名陌生人转入后数分钟内全额转出，"
                 f"夜间交易集中，与另外{rng.randint(3, 8)}个账户共用同一模拟器设备和IP。持卡人称出借银行卡获取报酬。定性：中转卡/跑分。",
                 rng.choice(["已结案", "已结案", "调查中"]))
        w.watch.append(dict(list_id=f"WL{len(w.watch) + 1:05d}", list_type="涉诈账户", entity_type="account", entity_value=aid,
                            source="公安推送", add_date=(AS_OF - timedelta(days=rng.randint(1, 15))).date()))
    for d, ip in zip(mule_devs, mule_ips):
        w.watch.append(dict(list_id=f"WL{len(w.watch) + 1:05d}", list_type="黑名单", entity_type="device", entity_value=d, source="内部调查", add_date=(AS_OF - timedelta(days=5)).date()))
        w.watch.append(dict(list_id=f"WL{len(w.watch) + 1:05d}", list_type="灰名单", entity_type="ip", entity_value=ip, source="内部调查", add_date=(AS_OF - timedelta(days=5)).date()))
    mule_ids = [a for _, a in mules]

    def victim_pool(n, age_lo=20, age_hi=75):
        pool = [c for c in normals if age_lo <= cust_by_id[c[0]]["age"] <= age_hi]
        return rng.sample(pool, n)

    # ------------ T_KF 冒充客服: remote control login then big transfers to new payee -----
    for cid, aid in victim_pool(15, 22, 55):
        t0 = daytime(rand_time(AS_OF - timedelta(days=60), AS_OF - timedelta(days=2)))
        nd = w.add_device("未知设备")
        w.login(t0, cid, aid, w.device_of(cid), cust_by_id[cid]["city"], remote=True)
        payee = rng.choice(mule_ids)
        total = 0
        for k in range(rng.randint(2, 4)):
            amt = rng.choice([9800, 19800, 30000, 50000])
            total += amt
            w.txn(t0 + timedelta(minutes=3 + 4 * k), aid, payee, amt, "转账", rng.choice(["退款保证金", "解除会员", "注销账户"]), w.device_of(cid))
        case(cid, aid, "T_KF", "受害人", total, t0 + timedelta(days=1),
             f"受害人接到自称电商平台客服电话，称会员需注销否则扣费，被诱导下载屏幕共享软件，登录手机银行后{k + 1}笔转账至陌生账户{payee}，"
             f"合计{total}元，首笔转账距登录不足10分钟。")
    # ------------ T_SD 刷单返利: small rebates first, increasing amounts, multiple new payees -----
    for cid, aid in victim_pool(15, 18, 40):
        t0 = daytime(rand_time(AS_OF - timedelta(days=50), AS_OF - timedelta(days=5)))
        amt, total = 100, 0
        for k in range(rng.randint(5, 9)):
            payee = rng.choice(mule_ids)
            w.txn(t0 + timedelta(hours=k * 5), aid, payee, amt, "转账", rng.choice(["刷单任务", "做任务", "充值"]), w.device_of(cid))
            total += amt
            if k < 2:
                w.txn(t0 + timedelta(hours=k * 5, minutes=30), ext(), aid, amt * 1.1, "转账", "返利佣金", cp_name=fake_name())
                total -= amt * 1.1
            amt = round(amt * rng.uniform(1.8, 2.6))
        case(cid, aid, "T_SD", "受害人", total, t0 + timedelta(days=3),
             f"受害人在社交群接到兼职刷单任务，前两单获小额返利，后续任务金额逐笔递增，向多个不同账户转账共{k + 1}笔，后无法提现。")
    # ------------ T_SZP 杀猪盘/投资理财: weeks of increasing transfers to same payee, night -----
    for cid, aid in victim_pool(10, 30, 60):
        payee = rng.choice(mule_ids)
        t0 = rand_time(AS_OF - timedelta(days=85), AS_OF - timedelta(days=40))
        amt, total = 2000, 0
        for k in range(rng.randint(5, 8)):
            t = (t0 + timedelta(days=k * 5)).replace(hour=rng.choice([22, 23, 0, 1]))
            w.txn(t, aid, payee, amt, "转账", rng.choice(["投资", "充值保证金", "理财入金"]), w.device_of(cid))
            total += amt
            amt = round(amt * rng.uniform(1.5, 2.2), -2)
        case(cid, aid, "T_SZP", "受害人", total, t0 + timedelta(days=45),
             f"受害人经婚恋网站结识网友，被引导至虚假投资平台，前期小额获利后连续加大投入，{k + 1}次转账至同一账户，多在深夜操作，平台关闭后报案。")
    # ------------ T_GJF 冒充公检法: elderly, near-total balance to '安全账户' in one shot -----
    for cid, aid in victim_pool(10, 55, 78):
        t0 = daytime(rand_time(AS_OF - timedelta(days=70), AS_OF - timedelta(days=2)))
        w.login(t0 - timedelta(minutes=5), cid, aid, w.add_device("未知设备"), rng.choice(REMOTE_CITIES), new_device=True)
        amt = rng.choice([80000, 150000, 260000, 300000])
        w.txn(t0 - timedelta(days=3), ext(2), aid, amt, "理财赎回", "理财到期", cp_name="本行理财")
        w.txn(t0, aid, rng.choice(mule_ids), amt * .98, "转账", "安全账户", cp_name="安全账户")
        case(cid, aid, "T_GJF", "受害人", amt * .98, t0 + timedelta(days=1),
             f"受害人接到自称公安局民警电话，称其涉嫌洗钱需配合调查，要求将资金转入'安全账户'核查。受害人赎回理财后一次性转出{amt * .98:.0f}元，"
             f"转账前在新设备异地登录。")

    # ------------ benign look-alikes ------------
    # (1) 个体工商户: many inbound, fast outbound to suppliers, OLD account -> 快进快出 lookalike
    for _ in range(25):
        cid = w.add_customer(age=rng.randint(30, 55), occ="个体工商户")
        aid = w.add_account(cid, AS_OF - timedelta(days=rng.randint(20, 80)) if rng.random() < .35 else None)
        dev = w.device_of(cid)
        for _ in range(rng.randint(20, 40)):
            t = daytime(rand_time(AS_OF - timedelta(days=30), AS_OF))
            amt = rng.uniform(200, 5000)
            w.txn(t, ext(), aid, amt, "转账", "货款", cp_name=fake_name())
            if rng.random() < .5:
                w.txn(t + timedelta(minutes=rng.randint(5, 50)), aid, ext(3), amt * .9, "转账", "进货", dev, cp_name="供应商")
        w.login(daytime(AS_OF - timedelta(days=3)), cid, aid, dev, cust_by_id.get(cid, {"city": "杭州"})["city"] if cid in cust_by_id else "杭州")
    # (2) 学生 AA/红包: many tiny transfers to many friends
    for _ in range(25):
        cid = w.add_customer(age=rng.randint(18, 23), occ="学生")
        aid = w.add_account(cid, AS_OF - timedelta(days=rng.randint(20, 85)))
        dev = w.device_of(cid)
        for _ in range(rng.randint(10, 20)):
            w.txn(daytime(rand_time(AS_OF - timedelta(days=30), AS_OF)), aid, rng.choice(normals)[1], rng.uniform(5, 120), "转账", rng.choice(["AA", "红包", "奶茶"]), dev)
    # (3) 老年客户购买理财: large transfers to own wealth product (not fraud)
    for _ in range(20):
        cid = w.add_customer(age=rng.randint(60, 78), occ="退休")
        aid = w.add_account(cid)
        dev = w.device_of(cid)
        w.txn(daytime(rand_time(AS_OF - timedelta(days=60), AS_OF)), aid, ext(2), rng.choice([100000, 200000, 300000]), "理财申购", "购买理财", dev, cp_name="本行理财")
    # (4) 用户自用远程协助 (家人远程帮忙操作)，小额转账给熟人
    for cid, aid in victim_pool(10, 60, 80):
        t0 = daytime(rand_time(AS_OF - timedelta(days=40), AS_OF))
        w.login(t0, cid, aid, w.device_of(cid), cust_by_id[cid]["city"], remote=True)
        w.txn(t0 + timedelta(minutes=5), aid, rng.choice(normals)[1], rng.uniform(100, 2000), "转账", "生活费", w.device_of(cid))
    plant_network_signals(w)
    return w


def plant_network_signals(w: W) -> None:
    """Plant deterministic identity-sharing pairs + a benign public-WiFi hub.

    Runs after the baseline population is generated and uses its own RNG, so the seeded
    baseline (row counts, metrics, rule hits) is unchanged. Only customer identity fields
    and selected login IP/device values are mutated:
      * masked identifiers become unique (so random 4-digit collisions are not identity matches)
      * 6 same-ID pairs (strong evidence -> auto merged)
      * 4 same-phone pairs (0.60 -> manual review)
      * 2 same-device pairs (0.50 -> manual review)
      * 30 normal customers in 杭州 share one public-WiFi IP (high-frequency media -> downweighted)
    """
    r2 = random.Random(20261216)
    for i, c in enumerate(w.customers):
        c["id_no_masked"] = f"3301**********{i + 1:04d}"
        c["phone"] = f"1{r2.choice('3578')}{r2.randint(0, 9)}****{i + 1:04d}"

    acc_of = {a["customer_id"]: a["account_id"] for a in w.accounts}
    case_accts = {c["account_id"] for c in w.cases}
    logins_by_cust: dict[str, list[dict]] = {}
    for lg in w.logins:
        logins_by_cust.setdefault(lg["customer_id"], []).append(lg)
    eligible = [c["customer_id"] for c in w.customers
                if c["risk_level"] == "低" and c["city"] == "杭州"
                and acc_of.get(c["customer_id"]) not in case_accts
                and logins_by_cust.get(c["customer_id"])]
    r2.shuffle(eligible)
    cust = {c["customer_id"]: c for c in w.customers}

    def take(n: int) -> list[str]:
        out = eligible[:n]
        del eligible[:n]
        return out

    # 6 strong identity pairs: same masked ID (+ same name/phone/age/city)
    strong = take(12)
    for i in range(0, len(strong), 2):
        src, dst = cust[strong[i]], cust[strong[i + 1]]
        for f in ("id_no_masked", "phone", "name", "age", "gender", "city"):
            dst[f] = src[f]
    # 4 same-phone pairs only (manual review band)
    phone_pairs = take(8)
    for i in range(0, len(phone_pairs), 2):
        cust[phone_pairs[i + 1]]["phone"] = cust[phone_pairs[i]]["phone"]
    # 2 same-device pairs (non-emulator device used by exactly 2 customers -> 0.50 review)
    dev_pairs = take(4)
    for i in range(0, len(dev_pairs), 2):
        a, b = dev_pairs[i], dev_pairs[i + 1]
        a_dev = logins_by_cust[a][0]["device_id"]
        for lg in logins_by_cust[b]:
            lg["device_id"] = a_dev
    # public-WiFi hub: 30 normal customers share one IP (high-frequency -> downweighted)
    hub = take(30)
    for cid in hub:
        for lg in logins_by_cust[cid]:
            lg["ip"] = "10.99.0.1"


# --------------------------------------------------------------- rules
RULES_CONFIG = [  # synthetic decision-engine config (with thresholds -> restricted!)
    ("R001", "中转卡快进快出", ["M001", "M005"], "M001 >= {t1} AND M005 = 1", {"t1": 0.8}, ["T_ZZK"], "延迟到账"),
    ("R002", "多对手入账聚集", ["M002", "M005"], "M002 >= {t1} AND M005 = 1", {"t1": 8}, ["T_ZZK"], "加强验证"),
    ("R003", "夜间高频交易", ["M004", "M003"], "M004 >= {t1} AND M003 >= {t2}", {"t1": 0.5, "t2": 5}, ["T_ZZK", "T_SZP"], "加强验证"),
    ("R004", "共用设备团伙", ["M010"], "M010 >= {t1}", {"t1": 4}, ["T_ZZK"], "电话核实"),
    ("R005", "远程控制后转账", ["M008", "M020"], "M008 >= 1 AND M020 >= {t1}", {"t1": 1}, ["T_KF"], "拦截"),
    ("R006", "递增转账序列", ["M016"], "M016 >= {t1}", {"t1": 3}, ["T_SD", "T_SZP"], "电话核实"),
    ("R007", "敏感备注转账", ["M022"], "M022 >= {t1}", {"t1": 1}, ["T_SD", "T_SZP", "T_GJF", "T_KF"], "加强验证"),
    ("R008", "老年客户大额转出", ["M021", "M006"], "M021 >= {t1} AND M006 >= 1", {"t1": 0.6}, ["T_GJF"], "电话核实"),
    ("R009", "命中涉诈名单", ["M015"], "M015 >= {t1}", {"t1": 1}, ["T_ZZK", "T_KF", "T_SD", "T_SZP", "T_GJF"], "止付"),
    ("R010", "新设备异地登录后转账", ["M009", "M020"], "M009 >= {t1} AND M020 >= 1", {"t1": 1}, ["T_GJF", "T_ZZK"], "延迟到账"),
]


def write(w: W):
    SRC.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        DB.unlink()
    con = duckdb.connect(str(DB))
    import pandas as pd  # noqa: F401  (duckdb accepts list-of-dict via pandas)
    from datetime import date
    for name, rows in [("customers", w.customers), ("accounts", w.accounts), ("cards", w.cards), ("devices", w.devices),
                       ("merchants", w.merchants), ("txns", w.txns), ("login_events", w.logins), ("cases", w.cases),
                       ("watchlists", w.watch)]:
        df = pd.DataFrame(rows)
        # pandas>=3.0: str cols get native `str` dtype and datetime.date cols stay `object`,
        # neither of which duckdb's register() accepts -> rebuild with concrete dtypes.
        for c in df.columns:
            if df[c].dtype != "object":
                df[c] = df[c].astype(object)
            if df[c].map(type).eq(date).any():
                df[c] = pd.to_datetime(df[c].dropna().apply(lambda x: x.isoformat()))
        con.register("df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM df")
        con.unregister("df")
    con.execute("CREATE TABLE meta AS SELECT TIMESTAMP '2026-12-15 23:59:59' AS as_of")
    # rule thresholds table (restricted) + rule_hits produced by evaluating rules on metrics later (ci/build_hits)
    th = [dict(rule_id=r[0], param=k, value=v) for r in RULES_CONFIG for k, v in r[4].items()]
    df = pd.DataFrame(th)
    for c in df.columns:
        df[c] = df[c].astype(object)
    con.register("df", df); con.execute("CREATE TABLE rule_thresholds AS SELECT * FROM df"); con.unregister("df")
    con.close()
    cfg = [dict(rule_id=r[0], name=r[1], metrics=r[2], expression=r[3], params=r[4], typologies=r[5], action=r[6],
                enabled=True, updated_at="2026-11-20T10:00:00Z", owner="策略团队-张策略(虚构)") for r in RULES_CONFIG]
    (SRC / "decision_engine_rules.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2))
    with open(SRC / "case_notes.jsonl", "w") as f:
        for n in w.notes:
            f.write(json.dumps(n, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    w = build()
    write(w)
    print(f"customers={len(w.customers)} accounts={len(w.accounts)} txns={len(w.txns)} logins={len(w.logins)} "
          f"cases={len(w.cases)} watchlists={len(w.watch)} -> {DB}")
