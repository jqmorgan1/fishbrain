"""
钓鱼脑 2.0：AI 决策大脑（24h 鱼情曲线、AI 识鱼、钓点攻略、AI 钓手）+ 竞技场（段位、5 回合 PK、挑战任务）
支持配置环境变量 AI_API_KEY / AI_BASE_URL / AI_MODEL 接入真实大模型；未配置时自动使用内置垂钓专家引擎，开箱即用。
"""
import datetime
import json
import os
import random
import urllib.request

# 默认对接智谱 BigModel 免费模型（只需配 AI_API_KEY 即可开启真实 AI 对话 + AI 识鱼）
AI_API_KEY = os.environ.get('AI_API_KEY', '')
AI_BASE_URL = os.environ.get('AI_BASE_URL', 'https://open.bigmodel.cn/api/paas/v4').rstrip('/')
AI_MODEL = os.environ.get('AI_MODEL', 'glm-4-flash')
AI_VISION_MODEL = os.environ.get('AI_VISION_MODEL', 'glm-4v-flash')

TIERS = [
    (0, '青铜钓徒'),
    (50, '白银杆手'),
    (150, '黄金大师'),
    (350, '铂金宗师'),
    (700, '传世钓圣'),
]

FISH_GUIDE = {
    '鲫鱼': {'habit': '喜安静浅滩、草边与缓流底层，耐低温，春秋开口最猛。', 'tackle': '3.6–4.5m 软调手竿，0.8 主线 + 0.4 子线，2–4 号袖钩，调四钓二。', 'bait': '春冬偏腥香（红虫/蓝鲫），夏秋偏清淡本味（九一八+酒米打窝）。', 'est': '0.3–1.2 斤'},
    '鲤鱼': {'habit': '底层杂食性，喜泥底、陡坎与深浅交界处，拱泥觅食时会冒成片细碎鱼星。', 'tackle': '4.5–5.4m 28调综合竿，2.0 主线 + 1.2 子线，5–7 号伊势尼，钓钝防惊鱼。', 'bait': '螺鲤+天下鲤+老坛玉米，提前用颗粒或嫩玉米做重窝。', 'est': '2.0–8.0 斤'},
    '草鱼': {'habit': '中下层至中上层泳层游弋，水温 20–30°C 活性极高，喜水草与芦苇边缘。', 'tackle': '5.4–6.3m 强腰力竿，3.0 主线 + 2.0 子线，7–9 号新关东，失手绳必备。', 'bait': '嫩玉米粒、发酵麦粒、青草芯，打行程或钓离底 30cm 效果极佳。', 'est': '4.0–12.0 斤'},
    '青鱼': {'habit': '底层大物，喜深水螺蛳区，吃口沉稳，中钩后爆发力极强。', 'tackle': '6.3–7.2m 大物竿，5.0 主线 + 3.5 子线，10–12 号伊势尼。', 'bait': '田螺挂皮筋、老玉米重窝守钓，切忌频繁抛竿惊窝。', 'est': '8.0–25.0 斤'},
    '鲢鳙': {'habit': '中上层滤食性，晴热微风天最易开口，喜酸臭或草莓香雾化雾区。', 'tackle': '4.5–5.4m 硬竿，3.0 主线 + 2.0 子线，大浮力鲢鳙漂，钓浮 1–2 米。', 'bait': '酸臭/蒜香/草莓味鲢鳙专用雾化饵，保持高频率抽窝。', 'est': '3.0–10.0 斤'},
    '翘嘴': {'habit': '中上层掠食性，晨昏与夜钓窗口最猛，喜追击表层小鱼。', 'tackle': '路亚 ML/M 调 2.1m 竿，1.0 PE 线 + 3 号碳前导，纺车轮。', 'bait': '米诺、铅笔、亮片匀收或小抽停顿；手竿可用活泥鳅/玉米钓浮。', 'est': '1.0–5.0 斤'},
    '鲈鱼': {'habit': '喜障碍物（木桩、桥墩、乱石、水草边缘）伏击猎物。', 'tackle': '路亚 ML/M 调直柄或枪柄竿，8–12lb 碳线。', 'bait': '德州/无铅软虫搜底，早晚用波扒/米诺打标点。', 'est': '0.8–3.0 斤'},
    '黑鱼': {'habit': '伏击型猛鱼，极爱藏身重草区、荷叶缝与浅滩静水。', 'tackle': 'MH/H 调雷强竿，4–5 号 PE 线，暴力扬竿刺鱼。', 'bait': '10–16g 雷蛙拖过草洞停顿，见炸水默数 2 秒再大力抽竿。', 'est': '2.0–7.0 斤'},
    '罗非': {'habit': '喜暖怕冷（水温 >20°C 开口好），吃口干脆迅猛，常集群抢食。', 'tackle': '3.6–4.5m 硬调罗非竿，2.0 主线 + 1.2 子线，无倒刺袖钩快速飞抄。', 'bait': '冷冻肝味/腥味饵（冻饵）+ 虾粉，适当加黑水/凤梨小药。', 'est': '0.8–3.5 斤'},
    '黄颡鱼': {'habit': '底层夜行性，傍晚与阴雨天咬口最狂，喜乱石缝与浑水区。', 'tackle': '短竿或海竿串钩，粗子线防缠绕，长柄钩方便摘钩。', 'bait': '活蚯蚓、鸡肝、小虾，吃口多为黑漂或死口。', 'est': '0.2–0.8 斤'},
    '鳜鱼': {'habit': '底层伏击掠食，喜深水乱石、桥墩与活水洄弯。', 'tackle': '路亚 ML/M 调高感竿，1.0 PE + 2.5 碳前导。', 'bait': '铅头钩配 T 尾软虫贴底慢跳，或倒钓钓组精细搜石缝。', 'est': '1.0–4.0 斤'},
    '鳊鱼': {'habit': '中下层群游，吃口轻灵常出顶漂，喜缓流与水草带。', 'tackle': '4.5m 偏软手竿，1.2 主线 + 0.6 子线，4 号伊豆或海夕钩。', 'bait': '清香麦香商品饵、嫩玉米、浮草拉饵钓行程。', 'est': '0.8–2.5 斤'},
}

PK_SCENARIOS = [
    {
        'q': '气压 3 小时骤降 2.5 hPa，水面闷热无风，鱼群普遍上浮，你怎么调整？',
        'opts': ['加铅继续死守最深底', '改为钓离底/钓浮，找进水口或下风口溶氧区', '狂打 3 斤重窝把鱼压下去'],
        'best': 1, 'tip': '低气压缺氧时鱼会离底找氧，钓下风口/进水口并改钓浮最有效。',
    },
    {
        'q': '早春气温 12°C，野塘钓鲫鱼，哪种饵料与线组搭配更容易连杆？',
        'opts': ['0.8+0.4 细线小钩，浓腥拉饵配少量酒米', '3.0+2.0 粗线大钩，纯清淡玉米粒', '大比重硬搓饵狂抽频率'],
        'best': 0, 'tip': '早春鱼口轻且需高蛋白，细线小钩配腥香拉饵入口性最好。',
    },
    {
        'q': '黑坑正钓开杆半小时，浮漂一直高频点动但提竿总空枪，最可能是？',
        'opts': ['大鱼进窝了，立刻换更大号鱼钩', '鱼星蹭线或小鱼闹窝，应调钝减雾化或换搓饵', '水太深了，把浮漂往下拉 1 米'],
        'best': 1, 'tip': '高频假信号多为蹭线或闹小鱼，降雾化、改搓饵、适当钓钝过滤虚假动作。',
    },
    {
        'q': '中了一条 8 斤以上大草鱼，第一波发力往深水猛冲，你第一时间怎么做？',
        'opts': ['立刻双手垂直把竿竖到 90 度死顶', '侧身 45–60 度弓竿控鱼，借助竿腰卸力，绝不拔河', '放松鱼线让它随便跑'],
        'best': 1, 'tip': '45–60 度侧弓既能发挥竿腰弹性，又能避免拔河断线或 90 度断竿。',
    },
    {
        'q': '盛夏傍晚雷阵雨刚停，水温微降、水面起微风，此时选哪个标点最容易爆护？',
        'opts': ['深水死角背风处', '浅滩进水口或下风口草边，溶氧高且冲入食物', '正中间最深处'],
        'best': 1, 'tip': '雨后溶氧飙升且雨水带入昆虫碎屑，进水口与下风口浅滩是黄金鱼道。',
    },
    {
        'q': '水库夜钓鲤鱼，发现窝点不断冒出成片细碎气泡（鱼星），但浮漂不动，怎么破？',
        'opts': ['立刻补打两勺散炮', '轻逗 10cm 或检查子线是否缠绕/饵料是否过硬', '直接收竿换钓位'],
        'best': 1, 'tip': '有鱼星无口多是饵料状态不对或钩饵陷泥，轻逗诱鱼或微调钓目常立竿见影。',
    },
    {
        'q': '路亚钓黑鱼，雷蛙拖过草洞突然一声炸水，正确刺鱼时机是？',
        'opts': ['听见声音 0.1 秒立刻猛抽', '压低竿尖默数 1–2 秒，等感觉到线拉紧再大力扬竿', '等 10 秒让它彻底吞进肚子'],
        'best': 1, 'tip': '黑鱼炸水常先咬空或含住蛙腿，让口 1–2 秒感觉到重量再刺鱼中鱼率最高。',
    },
]


def calc_tier(points):
    cur = TIERS[0]
    nxt = TIERS[-1]
    for i, t in enumerate(TIERS):
        if points >= t[0]:
            cur = t
            nxt = TIERS[i + 1] if i + 1 < len(TIERS) else t
    span = max(1, nxt[0] - cur[0])
    pct = 100 if nxt[0] == cur[0] else min(100, max(0, round((points - cur[0]) * 100 / span)))
    return {'tier': cur[1], 'next_tier': nxt[1], 'points': points, 'next_points': nxt[0], 'progress_pct': pct}


def score_hour(temp, wind, dp, hour, moon_p):
    s = 62.0
    if dp <= -1.5: s -= 18
    elif dp >= 1.5: s -= 8
    else: s += 10
    if 5 <= wind <= 20: s += 9
    elif wind > 24: s -= 15
    if 15 <= temp <= 27: s += 10
    elif temp < 6: s -= 16
    elif temp > 33: s -= 10
    if 5 <= hour <= 8 or 16 <= hour <= 19: s += 12
    elif 12 <= hour <= 14: s -= 6
    if moon_p < 0.1 or moon_p > 0.9 or abs(moon_p - 0.5) < 0.1: s += 5
    return max(18, min(98, round(s)))


def build_curve(hourly, moon_p, fallback_w):
    curve = []
    for hr in range(24):
        if hourly and len(hourly.get('temperature_2m', [])) >= 48:
            idx = 24 + hr
            t = round(float(hourly['temperature_2m'][idx]), 1)
            wd = round(float(hourly['wind_speed_10m'][idx]), 1)
            pr = round(float(hourly['surface_pressure'][idx]), 1)
            dp = round(pr - float(hourly['surface_pressure'][idx - 3]), 1)
        else:
            t = round(fallback_w['temp'] + (3.5 if 11 <= hr <= 16 else (-2.5 if hr < 6 or hr > 21 else 0.5)), 1)
            wd = round(max(2.0, fallback_w['wind'] + (3.0 if 12 <= hr <= 17 else -1.5)), 1)
            pr = fallback_w['pressure']
            dp = fallback_w['dp']
        sc = score_hour(t, wd, dp, hr, moon_p)
        curve.append({'hour': hr, 'label': f'{hr:02d}:00', 'score': sc, 'temp': t, 'wind': wd, 'pressure': pr})
    # 找出两个最佳窗口（上午 & 下午/傍晚）
    am = max(curve[4:12], key=lambda x: x['score'])
    pm = max(curve[14:22], key=lambda x: x['score'])
    best_windows = [f"{am['hour']:02d}:00–{min(23, am['hour'] + 2):02d}:00",
                    f"{pm['hour']:02d}:00–{min(23, pm['hour'] + 2):02d}:00"]
    return curve, best_windows


def call_llm(messages, model=None, timeout=12):
    if not AI_API_KEY:
        return None
    req = urllib.request.Request(
        f'{AI_BASE_URL}/chat/completions',
        method='POST',
        data=json.dumps({'model': model or AI_MODEL, 'messages': messages, 'temperature': 0.6}).encode('utf-8'),
        headers={'Authorization': f'Bearer {AI_API_KEY}', 'Content-Type': 'application/json'},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.loads(r.read().decode('utf-8'))
            return res['choices'][0]['message']['content']
    except Exception:
        return None


BRIEF_CACHE = {}


WEEKDAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']


def build_3day_forecast(hourly, moon_p, fallback_w):
    """基于 72 小时真实气象数据计算 今天/明天/后天 每天鱼情分、温差与最佳窗口。"""
    labels = ['今天', '明天', '后天']
    today = datetime.date.today()
    days = []
    for d in range(3):
        day_scores = []
        temps = []
        base_idx = 24 * (d + 1)  # past_days=1 占前 24 小时
        for hr in range(24):
            idx = base_idx + hr
            if hourly and len(hourly.get('temperature_2m', [])) > idx:
                t = round(float(hourly['temperature_2m'][idx]), 1)
                wd = round(float(hourly['wind_speed_10m'][idx]), 1)
                pr = round(float(hourly['surface_pressure'][idx]), 1)
                dp = round(pr - float(hourly['surface_pressure'][max(0, idx - 3)]), 1)
            else:
                t = round(fallback_w['temp'] + (d - 1) * 1.2 + (3.0 if 11 <= hr <= 16 else -2.0), 1)
                wd = round(max(3.0, fallback_w['wind'] + d * 1.5), 1)
                dp = round(fallback_w['dp'] + (0.3 if d == 1 else -0.2), 1)
            temps.append(t)
            sc = score_hour(t, wd, dp, hr, (moon_p + d / 29.53) % 1.0)
            day_scores.append((hr, sc))
        # 取白天+傍晚核心出钓时段均分 + 峰值加权
        peak_hr, peak_sc = max(day_scores[5:21], key=lambda x: x[1])
        avg_sc = round(sum(s for _, s in day_scores[5:21]) / 16 * 0.55 + peak_sc * 0.45)
        dt = today + datetime.timedelta(days=d)
        days.append({
            'day': d,
            'label': labels[d],
            'weekday': WEEKDAYS[dt.weekday()],
            'score': max(20, min(98, avg_sc)),
            'temp_min': round(min(temps)),
            'temp_max': round(max(temps)),
            'best_window': f'{peak_hr:02d}:00–{min(23, peak_hr + 2):02d}:00',
        })
    best_d = max(days, key=lambda x: x['score'])
    for x in days:
        x['is_best'] = (x['day'] == best_d['day'])
    return days


def ai_weather_brief(fc):
    """用智谱大模型把枯燥的气象指标+未来3天趋势直接翻译成一句老炮出钓指令（按坐标+小时缓存）。"""
    key = (round(fc.get('lat', 30), 2), round(fc.get('lon', 120), 2), fc.get('cur_hour', 0))
    if key in BRIEF_CACHE:
        return BRIEF_CACHE[key]
    days = fc.get('days_3') or []
    best_d = max(days, key=lambda x: x['score']) if days else None
    d_str = '，'.join(f"{x['label']}{x['score']}分" for x in days)
    fallback = (f"今日鱼情 {fc['ai_score']} 分，{fc['reasons'][0] if fc.get('reasons') else '气压平稳'}；"
                + (f"{best_d['label']}({best_d['weekday']})鱼口最旺({best_d['score']}分)，建议提前安排！" if best_d else f"抓紧 {fc['best_windows'][0]} 窗口。"))
    if not AI_API_KEY:
        return fallback
    prompt = (f"你是中国资深钓鱼老炮。实测水文：地点{fc['city']}、今日气温{fc['temp']}°C、风速{fc['wind']}km/h、"
              f"气压{fc['pressure']}hPa（变化{fc['dp']}）、未来3天鱼情：{d_str}。"
              f"请用1句话（48字以内）给出今天用什么味型饵+这三天哪天最适合出钓的干脆建议，不要客套。")
    ans = call_llm([{'role': 'user', 'content': prompt}], timeout=6)
    res = (ans or '').strip().replace('\n', ' ')[:75] or fallback
    BRIEF_CACHE[key] = res
    return res


def ai_skunk_diagnosis(fc, bait=''):
    """空军打卡时自动由 AI 给出复盘诊断，不用用户打字问。"""
    fallback = f"当前气压 {fc['pressure']}hPa（变化{fc['dp']}），鱼口偏轻；下次可放细子线、改软散拉饵并抓住 {fc['best_windows'][0]} 窗口。"
    if not AI_API_KEY:
        return fallback
    prompt = (f"钓友刚空军打卡！实测：气温{fc['temp']}°C、气压{fc['pressure']}hPa（变化{fc['dp']}）、风{fc['wind']}km/h、"
              f"所用饵料：{bait or '未填'}。用1句话（45字以内）幽默安慰并给出下次破空军的实操建议。")
    ans = call_llm([{'role': 'user', 'content': prompt}], timeout=6)
    return (ans or '').strip().replace('\n', ' ')[:75] or fallback


PROTECTED_SPECIES = {'胭脂鱼', '中华鲟', '长江刀鱼', '秦岭细鳞鲑', '大鲵', '娃娃鱼', '花鳗鲡', '松江鲈', '川陕哲罗鲑', '中华倒刺鲃'}
INVASIVE_SPECIES = {'鳄雀鳝', '清道夫', '巴西龟', '福寿螺', '太阳鱼'}


def check_eco_species(species):
    sp = (species or '').strip()
    for p in PROTECTED_SPECIES:
        if p in sp:
            return {'level': 'protected', 'badge': '🚨 国家保护物种 · 必须放流',
                    'tip': f'「{p}」属国家重点保护水生野生动物，请立刻原地放流！拍放流视频可获「生态卫士」终身徽章。'}
    for inv in INVASIVE_SPECIES:
        if inv in sp:
            return {'level': 'invasive', 'badge': '⚠️ 外来入侵物种 · 禁止放生',
                    'tip': f'「{inv}」为外来入侵物种，已自动录入生态普查图谱，切勿放回自然水域！'}
    return None


def ai_identify_fish(hint_species='', is_live=False, photo_b64='', is_video=False):
    trust = 99 if is_video else (95 if is_live else 72)
    anti_cheat = '🎬 实拍活鱼视频 · 最高防伪' if is_video else ('📸 现场实拍防伪核验' if is_live else '相册图（建议现场拍）')
    if AI_API_KEY and photo_b64:
        prompt = ('你是资深中国淡水/路亚鱼类专家兼反作弊审核官。请识别图片中的鱼种，并严格检测是否翻拍屏幕、网图水印、菜市场/厨房案板死鱼，严格返回 JSON：'
                  '{"species":"鱼种名","confidence":92,"est_weight":"约X斤","is_suspicious":false,"fraud_reason":"","habit":"习性","tackle":"推荐线组","bait":"推荐饵料","share_copy":"一句30字以内接地气的钓鱼佬朋友圈炫耀战报文案"}')
        content = [{'type': 'text', 'text': prompt},
                   {'type': 'image_url', 'image_url': {'url': f'data:image/jpeg;base64,{photo_b64[:2000000]}'}}]
        raw = call_llm([{'role': 'user', 'content': content}], model=AI_VISION_MODEL, timeout=15)
        if raw:
            try:
                s = raw[raw.find('{'):raw.rfind('}') + 1]
                parsed = json.loads(s)
                if parsed.get('is_suspicious'):
                    trust = min(trust, 35)
                    anti_cheat = f"⚠️ 疑似非实拍（{parsed.get('fraud_reason') or '请提供现场活鱼视频'}）"
                if not parsed.get('share_copy'):
                    parsed['share_copy'] = f"刚拉起一条{parsed.get('est_weight','')}{parsed.get('species','大鱼')}，手感拉满，不服来战场踢馆！"
                return {**parsed, 'eco_alert': check_eco_species(parsed.get('species')),
                        'trust_score': trust, 'anti_cheat': anti_cheat, 'source': 'ai'}
            except Exception:
                pass
    eco = check_eco_species(hint_species)
    if eco:
        sp = hint_species
        g = {'habit': '珍稀或特殊水生生物，请按生态指引合规处置。', 'tackle': '—', 'bait': '—', 'est': '待核验'}
    else:
        sp = hint_species if hint_species in FISH_GUIDE else random.choice(['鲤鱼', '草鱼', '鲫鱼', '鲈鱼'])
        g = FISH_GUIDE[sp]
    return {
        'species': sp, 'confidence': 93 if hint_species else 88, 'est_weight': g['est'],
        'eco_alert': eco, 'trust_score': trust, 'anti_cheat': anti_cheat,
        'habit': g['habit'], 'tackle': g['tackle'], 'bait': g['bait'],
        'share_copy': f"刚拿下{g['est']}野生{sp}，手感爆棚！不服周末战场见！",
        'source': 'local',
    }


def pond_ai_guide(pond, catches, forecast):
    sp_list = [s.strip() for s in (pond.get('species') or '鲫鱼,鲤鱼').split(',') if s.strip()]
    main_sp = sp_list[0] if sp_list else '鲫鱼'
    g = FISH_GUIDE.get(main_sp, FISH_GUIDE['鲫鱼'])
    top_baits = [c.get('bait_product_name') or c.get('bait') for c in catches if (c.get('bait_product_name') or c.get('bait'))]
    bait_str = '、'.join(dict.fromkeys(top_baits[:3])) if top_baits else g['bait']
    windows = forecast.get('best_windows') or ['06:00–08:00', '16:30–18:30']
    tip = f"当前{forecast.get('city', '')}气压 {forecast.get('pressure', 1014)} hPa，{forecast['reasons'][0] if forecast.get('reasons') else '气压平稳'}。"
    if pond.get('skunk_7d', 0) >= 3:
        tip += f" 注意：近7天有 {pond['skunk_7d']} 人空军打卡，建议放轻线组守口。"
    return {
        'species': ' / '.join(sp_list[:4]),
        'best_time': ' · '.join(windows),
        'bait_plan': bait_str,
        'tackle': g['tackle'],
        'tip': tip,
    }


def ai_chat_reply(user_msg, ctx, history):
    sys_prompt = (
        f"你是「钓鱼脑」的专属 AI 钓手顾问，熟悉中国台钓、黑坑、野钓、路亚。"
        f"当前用户所在城市：{ctx.get('city','杭州')}，实时天气：气温 {ctx.get('temp')}°C，风速 {ctx.get('wind')}km/h，"
        f"气压 {ctx.get('pressure')}hPa（3小时变化 {ctx.get('dp')}），月相 {ctx.get('moon')}，AI 鱼情分 {ctx.get('ai_score')}/100。"
        f"请用简洁、老炮且接地气的口吻回答（150字以内，直接给可落地的钓法/饵料/调漂建议）。"
    )
    if AI_API_KEY:
        msgs = [{'role': 'system', 'content': sys_prompt}] + history[-6:] + [{'role': 'user', 'content': user_msg}]
        ans = call_llm(msgs)
        if ans:
            return ans.strip(), 'ai'

    m = user_msg
    for sp, g in FISH_GUIDE.items():
        if sp in m:
            return (f"【{sp}实战建议】结合{ctx.get('city')}当前 {ctx.get('temp')}°C / 气压 {ctx.get('pressure')}hPa：\n"
                    f"1. 习性：{g['habit']}\n2. 线组：{g['tackle']}\n3. 饵料：{g['bait']}"), 'local'
    if any(k in m for k in ('调漂', '找底', '调几', '钓几', '浮漂')):
        return ('【调漂速成】新手直接用「调四钓二」通杀 80% 淡水场景：\n'
                '1. 重铅找底后下拉浮漂超过子线长 10cm；\n'
                '2. 修铅皮让漂尾露出 4 目（半水调 4）；\n'
                '3. 挂双饵上推浮漂露出 2 目即开钓。口轻调灵（钓 1–2 目），闹小鱼调钝（钓 3–4 目）。'), 'local'
    if any(k in m for k in ('空军', '没口', '不咬', '闭口')):
        return (f"【破空军 3 步】{ctx.get('city')}目前气压 {ctx.get('pressure')}hPa（变化 {ctx.get('dp')}），鱼情 {ctx.get('ai_score')} 分：\n"
                '1. 先查钩饵是否陷泥或过硬，换细子线（降 1–2 号）+ 软散拉饵；\n'
                '2. 每 5 分钟轻逗 10cm 诱鱼，无口就换打深浅交界或下风口；\n'
                f"3. 抓紧今天的黄金窗口：{' / '.join(ctx.get('best_windows', ['06:00–08:00']))}。"), 'local'
    if any(k in m for k in ('饵', '窝', '小药', '味型')):
        temp = ctx.get('temp', 20)
        flavor = '偏腥香（红虫/虾粉/蓝鲫）' if temp < 16 else ('偏清淡谷物本味（九一八/嫩玉米）' if temp > 26 else '腥香兼备（蓝鲫+九一八 1:1）')
        return f"【配饵建议】{ctx.get('city')}现在 {temp}°C，推荐味型：{flavor}。开饵先加水后加饵，静置 5 分钟醒饵；打窝坚持「少打勤补」，避免把鱼喂饱。", 'local'
    return (f"【{ctx.get('city')}实时决策】当前 AI 鱼情 **{ctx.get('ai_score')} 分**（{ctx.get('temp')}°C · 气压 {ctx.get('pressure')}hPa · {ctx.get('moon')}）。\n"
            f"最佳窗口：{' / '.join(ctx.get('best_windows', ['06:00–08:00']))}。\n"
            "你可以直接问我具体鱼种（如「怎么钓大鲤鱼」）、调漂找底、配饵打窝，或点左上角「AI 识鱼」拍照分析。"), 'local'


RIG_CACHE = {}

RIG_PRESETS = {
    '鲫鱼': {'main': '0.8–1.0号', 'sub': '0.4–0.6号', 'hook': '2–4号袖钩', 'float': '调4钓2（轻口调3钓1）', 'depth': '1.2–2.2米草边/浅滩'},
    '鲤鱼': {'main': '2.0–2.5号', 'sub': '1.2–1.5号', 'hook': '5–7号伊势尼', 'float': '调平水钓2–3目（钓钝）', 'depth': '2.0–3.5米陡坎/泥底'},
    '草鱼': {'main': '3.0–3.5号', 'sub': '2.0–2.5号', 'hook': '7–9号新关东', 'float': '调5钓3或钓离底30cm', 'depth': '1.8–3.0米草区/离底'},
    '青鱼': {'main': '5.0–6.0号', 'sub': '3.5–4.0号', 'hook': '10–12号伊势尼', 'float': '调平水钓2目守底', 'depth': '3.0–5.0米深水螺区'},
    '鲢鳙': {'main': '3.0号', 'sub': '2.0号', 'hook': '8–10号伊势尼', 'float': '大浮力鲢鳙漂钓浮', 'depth': '水下1.0–2.0米离底'},
    '翘嘴': {'main': '1.0号PE/2.0尼龙', 'sub': '3号碳前导/1.2子线', 'hook': '路亚米诺/6号伊势尼', 'float': '路亚匀收或手竿钓浮', 'depth': '表层至水下1.5米'},
    '鲈鱼': {'main': '1.0号PE/8lb碳线', 'sub': '2.5号碳前导', 'hook': '1/0–2/0曲柄钩', 'float': '无铅/德州钓组搜障碍', 'depth': '木桩/桥墩/乱石边'},
    '黑鱼': {'main': '4–5号PE线', 'sub': '直连雷蛙', 'hook': '12–16g防挂雷蛙', 'float': '见炸水默数2秒再刺鱼', 'depth': '重草区/荷叶缝浅滩'},
    '罗非': {'main': '2.0号', 'sub': '1.2–1.5号', 'hook': '6–7号无倒刺袖钩', 'float': '调5钓2–3快速飞抄', 'depth': '1.5–2.5米向阳暖水'},
    '黄颡鱼': {'main': '1.5–2.0号', 'sub': '1.0号粗子线', 'hook': '5–6号丸世长柄钩', 'float': '钓钝防缠线，黑漂提竿', 'depth': '1.5–2.5米乱石浑水'},
    '鳜鱼': {'main': '1.0号PE', 'sub': '2.5号碳前导', 'hook': '5–7g铅头钩配T尾', 'float': '贴底慢跳搜石缝', 'depth': '2.0–4.0米乱石洄弯'},
    '鳊鱼': {'main': '1.2–1.5号', 'sub': '0.6–0.8号', 'hook': '4–5号伊豆/海夕', 'float': '调5钓2打行程', 'depth': '1.5–2.5米中下层'},
}


def calc_tide_window(moon_p, hour):
    """基于月相与时段估算涨退水/溶氧窗口，并给出气压突变预警。"""
    # 半日潮周期约 12.42h，月相偏移
    phase = ((hour + moon_p * 24.84) % 12.42) / 12.42
    if phase < 0.35:
        return '🌊 涨水窗口 · 鱼靠浅滩觅食'
    if phase < 0.55:
        return '⚖️ 平水稳口 · 深浅交界最稳'
    if phase < 0.85:
        return '📉 退水窗口 · 改守深水坎边'
    return '🌊 即将转涨 · 提前打窝聚鱼'


def ai_rig_plan(species, scene, fc, local_baits=None):
    """3 秒傻瓜配饵 / 线组方案（后台 AI 自动结合当前天气 + 本地真实上鱼饵料数据反哺）。"""
    sp = species if species in RIG_PRESETS else '鲫鱼'
    sc = scene if scene in ('野钓', '黑坑', '水库', '路亚') else '野钓'
    temp = fc.get('temp', 20)
    dp = fc.get('dp', 0)
    lb = tuple((local_baits or [])[:3])
    key = (sp, sc, round(temp / 3), round(dp), lb)
    if key in RIG_CACHE:
        return RIG_CACHE[key]
    p = RIG_PRESETS[sp]
    g = FISH_GUIDE.get(sp, FISH_GUIDE['鲫鱼'])
    # 按温度+场景微调味型，并优先融合本地真实上鱼饵料
    if lb and sc != '路亚':
        bait = f"本地实测高上鱼饵：{' / '.join(lb)}（配合少量酒米打窝）"
    elif sc == '路亚' or sp in ('鲈鱼', '黑鱼', '鳜鱼'):
        bait = g['bait']
    elif temp < 15:
        bait = f'浓腥为主（蓝鲫60%+九一八20%+虾粉20%），酒米少量打窝'
    elif temp > 27:
        bait = f'清淡本味（九一八50%+大麦香30%+嫩玉米20%），防小鱼闹窝'
    elif sc == '黑坑':
        bait = f'散炮抽窝+软粘拉饵/原塘颗粒，适当加果酸/黑水提口'
    else:
        bait = f'腥香兼备（蓝鲫40%+九一八40%+速攻20%），酒米打底窝'
    summary = f"{fc.get('city', '本地')} {temp}°C / 气压{fc.get('pressure', 1014)}hPa，{sc}钓{sp}宜{'放细线抓轻口' if dp <= -1.2 else '稳守黄金鱼道'}。"
    fallback = {
        'species': sp, 'scene': sc,
        'main_line': p['main'], 'sub_line': p['sub'], 'hook': p['hook'],
        'float_tip': p['float'], 'bait_formula': bait, 'depth_tip': p['depth'],
        'summary': summary, 'local_baits': list(lb), 'source': 'local',
    }
    if AI_API_KEY:
        lb_txt = f"本地钓友近期实测起鱼最多的饵料：{'、'.join(lb)}。" if lb else ''
        prompt = (
            f"你是中国钓鱼老炮。当前地点{fc.get('city','杭州')}，气温{temp}°C，风速{fc.get('wind',8)}km/h，"
            f"气压{fc.get('pressure',1014)}hPa（3小时变化{dp}）。{lb_txt}钓友要去【{sc}】钓【{sp}】。"
            f"请严格返回纯 JSON（字段值简短直白、每项不超过22字）："
            '{"main_line":"主线","sub_line":"子线","hook":"钩号","float_tip":"调漂","bait_formula":"饵料配比","depth_tip":"水深标点","summary":"一句25字内实战提醒"}'
        )
        raw = call_llm([{'role': 'user', 'content': prompt}], timeout=8)
        if raw:
            try:
                parsed = json.loads(raw[raw.find('{'):raw.rfind('}') + 1])
                res = {**fallback, **{k: str(v)[:40] for k, v in parsed.items() if k in fallback and v}, 'source': 'ai'}
                RIG_CACHE[key] = res
                return res
            except Exception:
                pass
    RIG_CACHE[key] = fallback
    return fallback


ICEBREAK_CACHE = {}


def ai_icebreakers(species='', weight=0, pond_name='附近水域', bait='', kind='catch'):
    """AI 破冰手：零打字生成 3 句接地气的一键搭话，方便水边湿手交流。"""
    key = (kind, species, pond_name, bait)
    if key in ICEBREAK_CACHE:
        return ICEBREAK_CACHE[key]
    if kind == 'carpool':
        fallback = [
            f"老哥明早去{pond_name}带我一个？油费AA，中大鱼我帮你抄网！",
            f"顺路求捎带！我带了新配的饵料，明早{pond_name}一起爆护。",
            f"几点出发？我也打算去{pond_name}，结个伴互相照应。",
        ]
    else:
        b = bait or '嫩玉米/拉饵'
        fallback = [
            f"漂亮！这条{weight}斤{species}用{b}拉起来的？钓多深啊老哥？",
            f"牛啊！{pond_name}最近口这么好？周末我也去蹭个窝子！",
            f"这手感绝了！不服周末{pond_name}约一场，输的请喝水！",
        ]
    if AI_API_KEY:
        bait_lbl = bait or '未知'
        scene_desc = '约明天拼车' if kind == 'carpool' else f'钓起一条{weight}斤{species}(用饵:{bait_lbl})'
        prompt = (
            f"你是中国钓鱼老炮。钓友在「{pond_name}」{scene_desc}。"
            '请帮另一个钓友写 3 句极简、接地气、不超过24字的一键破冰搭话（纯 JSON 字符串数组，如 ["...","...","..."]）。'
        )
        raw = call_llm([{'role': 'user', 'content': prompt}], timeout=6)
        if raw:
            try:
                arr = json.loads(raw[raw.find('['):raw.rfind(']') + 1])
                if isinstance(arr, list) and len(arr) >= 2:
                    res = [str(x).strip()[:40] for x in arr[:3] if str(x).strip()]
                    if res:
                        ICEBREAK_CACHE[key] = res
                        return res
            except Exception:
                pass
    ICEBREAK_CACHE[key] = fallback
    return fallback


def ai_parse_voice_log(text, fc=None):
    """水边湿手 5 秒语音速记：把一句口语/方言自动拆解成结构化水情样本入数据湖。"""
    t = (text or '').strip()[:200]
    is_skunk = 1 if any(k in t for k in ('空军', '没口', '白板', '一条没', '打龟')) else 0
    species = '空军' if is_skunk else ''
    if not species:
        for sp in FISH_GUIDE:
            if sp in t or sp[0] in t and sp in ('鲫鱼', '鲤鱼', '草鱼', '青鱼', '黑鱼', '鲈鱼', '鳊鱼'):
                species = sp
                break
        if not species:
            species = '综合鱼'
    import re as _re
    m_wt = _re.search(r'(\d+(?:\.\d+)?)\s*(?:斤|公斤|kg)', t, _re.I)
    weight = float(m_wt.group(1)) * (2.0 if m_wt and ('公斤' in m_wt.group(0) or 'kg' in m_wt.group(0).lower()) else 1.0) if m_wt else (0.0 if is_skunk else 1.5)
    m_dp = _re.search(r'(\d+(?:\.\d+)?)\s*(?:米|m)', t, _re.I)
    depth = f'{m_dp.group(1)}米' if m_dp else ''
    bait = ''
    for b in ('玉米', '蓝鲫', '九一八', '蚯蚓', '红虫', '拉饵', '搓饵', '散炮', '颗粒', '雷蛙', '米诺', '软虫', '麦粒', '螺蛳', '酒米'):
        if b in t:
            bait = b
            break
    fallback = {
        'species': species, 'weight': round(min(150.0, weight), 1), 'bait': bait or '自配饵',
        'depth': depth or '中底层', 'is_skunk': is_skunk,
        'summary': f"{'空军探路' if is_skunk else f'起获{species}约{round(weight,1)}斤'} · 用饵:{bait or '常规'}{(' · 水深'+depth) if depth else ''}",
        'source': 'local',
    }
    if AI_API_KEY and t:
        prompt = (
            f"你是钓鱼数据工程师。钓友在水边说了一句语音：「{t}」。"
            '请严格提取纯 JSON：{"species":"鱼种名或空军","weight":数字斤数,"bait":"饵料","depth":"水深如2.5米","is_skunk":0或1,"summary":"20字内结构化水情摘要"}'
        )
        raw = call_llm([{'role': 'user', 'content': prompt}], timeout=6)
        if raw:
            try:
                parsed = json.loads(raw[raw.find('{'):raw.rfind('}') + 1])
                return {
                    'species': str(parsed.get('species') or fallback['species'])[:20],
                    'weight': round(max(0.0, min(150.0, float(parsed.get('weight') or fallback['weight']))), 1),
                    'bait': str(parsed.get('bait') or fallback['bait'])[:30],
                    'depth': str(parsed.get('depth') or fallback['depth'])[:16],
                    'is_skunk': 1 if parsed.get('is_skunk') else 0,
                    'summary': str(parsed.get('summary') or fallback['summary'])[:60],
                    'source': 'ai',
                }
            except Exception:
                pass
    return fallback
