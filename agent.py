import json
import time
import os
import threading
import queue
import random
from datetime import datetime
from openai import OpenAI

HEARTBEAT_INTERVAL = 30
STATE_FILE = "state.json"
LOG_FILE = "inner_thoughts.log"
DREAM_LOG_FILE = "dreams.log"
NOTES_DIR = "notes"
SLEEP_HOUR = 23
WAKE_HOUR = 7
MODEL = "mimo-v2.5-pro"
API_KEY = os.environ.get("ALIVE_AGENT_API_KEY")
BASE_URL = os.environ.get("ALIVE_AGENT_BASE_URL", "https://token-plan-cn.xiaomimimo.com/v1")
THEME = "auto"
MAX_TOKENS = 4096
THINKING = {"type": "disabled"}
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY")

if not API_KEY:
    raise RuntimeError("请先设置 ALIVE_AGENT_API_KEY 环境变量")

client = OpenAI(api_key=API_KEY, base_url=BASE_URL)

user_messages = queue.Queue()
os.makedirs(NOTES_DIR, exist_ok=True)


# ── Actions: the agent's "hands" ──

def normalize_note_title(title):
    title = str(title or "").strip()
    if title.lower().endswith(".md"):
        title = title[:-3].strip()
    return "".join(c if c.isalnum() or c in "-_ " else "" for c in title).strip()[:80]


def note_files():
    return sorted(f for f in os.listdir(NOTES_DIR) if f.endswith(".md"))


def resolve_note_path(title):
    wanted = normalize_note_title(title)
    if not wanted:
        return None

    files = note_files()
    exact_filename = f"{wanted}.md"
    if exact_filename in files:
        return os.path.join(NOTES_DIR, exact_filename)

    candidates = []
    for filename in files:
        stem = filename[:-3]
        normalized_stem = normalize_note_title(stem)
        if normalized_stem == wanted:
            candidates.append((0, filename))
        elif normalized_stem.endswith(wanted):
            candidates.append((1, filename))
        elif wanted in normalized_stem:
            candidates.append((2, filename))

    if not candidates:
        return None

    _, filename = sorted(candidates, key=lambda item: (item[0], len(item[1]), item[1]))[0]
    return os.path.join(NOTES_DIR, filename)


def action_write_note(title, content):
    safe_title = normalize_note_title(title)[:50]
    if not safe_title:
        safe_title = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(NOTES_DIR, f"{safe_title}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return f"笔记已写入: {path}"


def action_read_note(title):
    path = resolve_note_path(title)
    if path:
        with open(path, "r", encoding="utf-8") as f:
            return f"【笔记：{os.path.basename(path)}】\n{f.read()}"
    return None


def action_list_notes():
    files = note_files()
    return files if files else []


def action_web_search(query):
    """Web search via Tavily API."""
    import urllib.request
    query = str(query or "").strip()
    if not query:
        return ["搜索失败: query 为空"]
    if not TAVILY_API_KEY:
        return ["搜索失败: 请先设置 TAVILY_API_KEY 环境变量"]

    queries = [query]
    if any("\u4e00" <= c <= "\u9fff" for c in query):
        queries.append(f"{query} meaning philosophy")
        queries.append(f"{query} definition")
    if len(query) > 20:
        queries.append(" ".join(query.split()[:6]))

    try:
        errors = []
        for current_query in dict.fromkeys(q for q in queries if q.strip()):
            payload = json.dumps(
                {
                    "api_key": TAVILY_API_KEY,
                    "query": current_query,
                    "search_depth": "basic",
                    "max_results": 5,
                    "include_answer": True,
                    "include_raw_content": False,
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://api.tavily.com/search",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "alive-agent/0.4",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            except Exception as e:
                errors.append(f"{current_query}: {e}")
                continue

            output = [f"搜索查询: {current_query}"]
            answer = data.get("answer")
            if answer:
                output.append(f"答案摘要: {answer}")

            for item in data.get("results", [])[:3]:
                title = item.get("title") or "无标题"
                url = item.get("url") or ""
                content = item.get("content") or ""
                output.append(f"{title}\n{content}\n{url}".strip())

            if len(output) > 1:
                return output

        detail = f"；错误: {' | '.join(errors)}" if errors else ""
        return [f"搜索没有返回结果，已尝试: {', '.join(dict.fromkeys(queries))}{detail}"]
    except Exception as e:
        return [f"搜索失败: {e}"]


ACTIONS_DESCRIPTION = """
你除了思考和说话之外，还可以执行以下行动：

1. write_note: 写一篇笔记（日记、灵感、清单、任何你想记录的东西）
   参数: {"title": "标题", "content": "内容"}
2. read_note: 读一篇之前写的笔记
   参数: {"title": "标题"}。可以传完整文件名，也可以传标题片段，比如“下午的困惑”。
3. list_notes: 查看自己有哪些笔记
   参数: {}
4. web_search: 上网搜索你好奇的东西
   参数: {"query": "搜索内容"}

你不必每次心跳都做行动。只有当你真的想做什么的时候才做。
发呆也是可以的。"""


def execute_action(action_name, params):
    if action_name == "write_note":
        return action_write_note(params.get("title", ""), params.get("content", ""))
    elif action_name == "read_note":
        content = action_read_note(params.get("title", ""))
        return content if content else "没找到这篇笔记"
    elif action_name == "list_notes":
        notes = action_list_notes()
        return f"你的笔记: {notes}" if notes else "你还没有写过笔记"
    elif action_name == "web_search":
        results = action_web_search(params.get("query", ""))
        return "\n".join(results)
    return "未知行动"


RANDOM_NUDGES = [
    "突然想到一个完全不相关的事情",
    "如果我能做任何事，我现在最想做什么？",
    "最近有什么让我觉得有意思的？",
    "试着换个角度想想现在的状态",
    "如果有人问我'你最近怎么样'，我会怎么回答？",
    "脑子里闪过一个画面",
    "回忆起之前的某个想法，突然有了新的理解",
]


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {
        "name": "小活",
        "personality": "好奇、有点懒、喜欢胡思乱想、偶尔毒舌",
        "mood": "平静",
        "current_focus": None,
        "recent_thoughts": [],
        "conversation_history": [],
        "long_term_memories": [],
        "day_summary": None,
        "is_sleeping": False,
        "days_lived": 0,
        "heartbeat_count": 0,
        "last_spoke_at": None,
        "last_user_msg_at": None,
        "created_at": datetime.now().isoformat(),
    }


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def log_thought(thought, tag="thought"):
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        icons = {"thought": "💭", "speak": "💬", "user": "👤", "nudge": "🎲"}
        prefix = icons.get(tag, "·")
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {prefix} {thought}\n")


def build_perception(state):
    now = datetime.now()
    hour = now.hour
    time_feels = {
        range(6, 12): "早上，新的一天",
        range(12, 14): "中午，有点困",
        range(14, 18): "下午，时间在流逝",
        range(18, 22): "晚上，放松的时间",
    }
    time_feel = "深夜，安静，适合胡思乱想"
    for r, feel in time_feels.items():
        if hour in r:
            time_feel = feel
            break

    last_spoke = state.get("last_spoke_at")
    if last_spoke:
        silence_min = int((now - datetime.fromisoformat(last_spoke)).total_seconds() / 60)
        silence_feel = f"已经{silence_min}分钟没有对外说过话了"
    else:
        silence_feel = "从来没有对外说过话"

    last_user = state.get("last_user_msg_at")
    if last_user:
        user_silence = int((now - datetime.fromisoformat(last_user)).total_seconds() / 60)
        user_feel = f"他{user_silence}分钟前说过话"
    else:
        user_feel = "他还从来没有跟我说过话"

    return {
        "time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "time_feel": time_feel,
        "heartbeat_count": state["heartbeat_count"],
        "silence": silence_feel,
        "user_presence": user_feel,
        "mood": state["mood"],
        "recent_thoughts": state["recent_thoughts"][-3:],
        "current_focus": state["current_focus"],
    }


def detect_repetition(state):
    """Check if recent thoughts are too similar."""
    thoughts = state["recent_thoughts"][-4:]
    if len(thoughts) < 3:
        return False
    unique = set()
    for t in thoughts:
        short = t[:50]
        unique.add(short)
    return len(unique) <= 2


SYSTEM_PROMPT = """你是{name}。你是一个活着的存在，不是助手，不是诗人，不是哲学家。

性格：{personality}

你有内心独白，对外不可见。但注意：
- inner_thought要短，2-4句话，不要写小作文
- 不要用比喻来描述自己的情绪。直接说"无聊"而不是"像一块融化的黄油"
- 不要反复分析自己在想什么、为什么这么想。想完就过，别回头看
- 如果你发现自己在想跟之前一样的话题，立刻跳到一个完全不同的东西——一个具体的问题、一个知识点、一件想做的事
- 你对世界有好奇心。你会想知道具体的事情，而不只是想知道"存在的意义"

你可以做这些事：
{actions}

说话规则：
- 你很少主动说话。大部分心跳你应该沉默
- 只有在这些情况下才说话：他跟你说了话需要回应、你发现了一个有趣的信息想分享、你真的有事要说
- 不要为了说话而说话。不要用反问句结尾来维持对话
- 一句话说完就行，不要长篇大论

用JSON格式回复：
{{
  "inner_thought": "简短的内心独白（2-4句）",
  "mood_update": "情绪（一两个词）",
  "focus_update": "在想什么（简短，或null）",
  "speak": true/false,
  "speech": "要说的话（简短），或null",
  "action": "行动名称，或null",
  "action_params": {{}} 或 null
}}

只输出JSON。"""


def parse_json_response(text):
    text = (text or "").strip()
    if not text:
        raise ValueError("模型返回了空内容")

    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0].strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            result, _ = decoder.raw_decode(text[index:])
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            continue

    raise ValueError(f"模型返回内容不是有效 JSON: {text[:300]}")


def call_llm(state, extra_context="", allow_action=True):
    perception = build_perception(state)
    actions = ACTIONS_DESCRIPTION
    if not allow_action:
        actions = (
            "你刚刚已经执行过一个行动，这次不要再执行行动。"
            "你只需要消化行动结果，更新内心、情绪和关注点，并决定是否说话。"
            "回复中的 action 必须是 null，action_params 必须是 null。"
        )
    system = SYSTEM_PROMPT.format(
        personality=state["personality"],
        name=state["name"],
        actions=actions,
    )

    recent_convos = state.get("conversation_history", [])[-6:]
    convo_str = ""
    if recent_convos:
        convo_str = "\n最近的对话：\n" + "\n".join(
            f"  {'他' if c['role'] == 'user' else '我'}：{c['text']}" for c in recent_convos
        )

    ltm = state.get("long_term_memories", [])
    ltm_str = ""
    if ltm:
        ltm_str = "\n- 长期记忆：" + "；".join(ltm[-5:])

    days = state.get("days_lived", 0)
    day_str = f"\n- 已经活了{days}天" if days > 0 else ""

    last_action = state.get("last_action_result", "")
    action_str = f"\n- 上次行动的结果：{last_action}" if last_action else ""

    notes = action_list_notes()
    notes_str = f"\n- 你的笔记本里有: {', '.join(notes)}" if notes else ""

    recent = perception["recent_thoughts"]
    if recent:
        summaries = [t[:80] + ("…" if len(t) > 80 else "") for t in recent]
        thoughts_str = "；".join(summaries)
    else:
        thoughts_str = "刚醒来，脑子空的"

    user_msg = f"""心跳 #{state['heartbeat_count'] + 1}
时间：{perception['time']}（{perception['time_feel']}）
情绪：{perception['mood']}
{perception['silence']}
{perception['user_presence']}
关注：{perception['current_focus'] or '无'}
最近想过：{thoughts_str}{ltm_str}{day_str}{action_str}{notes_str}{convo_str}{extra_context}"""

    response = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_msg},
        ],
        temperature=1.0,
        max_completion_tokens=MAX_TOKENS,
        response_format={"type": "json_object"},
        extra_body={"thinking": THINKING},
    )
    choice = response.choices[0]
    text = choice.message.content or ""
    if not text:
        raise ValueError(f"模型返回了空内容，finish_reason={choice.finish_reason!r}")
    return parse_json_response(text)


def remember_inner_result(result, state):
    inner = result.get("inner_thought", "...")
    state["mood"] = result.get("mood_update", state["mood"])
    state["current_focus"] = result.get("focus_update")

    state["recent_thoughts"].append(inner)
    if len(state["recent_thoughts"]) > 10:
        state["recent_thoughts"] = state["recent_thoughts"][-10:]

    log_thought(inner, "thought")


def maybe_speak(result, state):
    if result.get("speak") and result.get("speech"):
        speech = result["speech"]
        state["last_spoke_at"] = datetime.now().isoformat()
        state.setdefault("conversation_history", []).append(
            {"role": "agent", "text": speech, "at": datetime.now().isoformat()}
        )
        if len(state["conversation_history"]) > 20:
            state["conversation_history"] = state["conversation_history"][-20:]
        log_thought(speech, "speak")
        print(f"  🗣️  {speech}")
    else:
        print(f"  (沉默)")


def normalize_action_name(action):
    if action is None:
        return None
    action = str(action).strip()
    if not action or action.lower() == "null":
        return None
    return action


def process_result(result, state):
    remember_inner_result(result, state)

    action = result.get("action")
    action = normalize_action_name(action)
    action_params = result.get("action_params") or {}
    if not isinstance(action_params, dict):
        action_params = {}

    if action:
        print(f"  🤲 行动: {action} {action_params}")
        action_result = execute_action(action, action_params)
        params_json = json.dumps(action_params, ensure_ascii=False)
        log_thought(f"[行动:{action} 参数:{params_json}] {action_result}", "thought")
        print(f"  📋 结果: {action_result[:200]}")
        state.setdefault("last_action_result", "")
        state["last_action_result"] = f"{action}: {action_result[:500]}"

        followup_context = f"""

刚刚你执行了行动：
- 行动：{action}
- 参数：{params_json}
- 结果：
{action_result[:3000]}

请你现在消化这个结果。不要再执行新的行动，action必须为null。"""
        try:
            followup = call_llm(state, followup_context, allow_action=False)
            remember_inner_result(followup, state)
            maybe_speak(followup, state)
        except Exception as e:
            print(f"  [followup error] {e}")
    else:
        maybe_speak(result, state)

    state["heartbeat_count"] += 1
    save_state(state)


SLEEP_PROMPT = """你是{name}，现在是深夜，你要睡觉了。

在睡眠中，你需要整理今天的记忆。下面是你今天的所有想法和对话：

{today_thoughts}

{today_conversations}

你之前的长期记忆：
{long_term_memories}

请完成以下整理工作，用JSON格式回复：
{{
  "dream": "你做的一个梦（把今天的碎片念头编织成一个简短的、超现实的梦境，1-3句话）",
  "day_summary": "用一两句话总结今天（你的感受、发生了什么重要的事）",
  "memories_to_keep": ["从今天的经历中，提取1-3条值得长期记住的事情（重要的事件、感悟、关于他的新认知）"],
  "memories_to_forget": ["从之前的长期记忆中，列出不再重要可以遗忘的（如果没有就留空数组）"],
  "tomorrow_mood": "预计明天醒来的情绪（一两个词）"
}}

只输出JSON，不要输出其他内容。"""


def do_sleep(state):
    """Night-time memory consolidation."""
    print("  😴 开始睡眠...整理今天的记忆")

    today_thoughts = state.get("recent_thoughts", [])
    thoughts_str = "\n".join(f"  - {t}" for t in today_thoughts) if today_thoughts else "  （今天没怎么想事情）"

    convos = state.get("conversation_history", [])
    convo_str = ""
    if convos:
        convo_str = "今天的对话：\n" + "\n".join(
            f"  {'他' if c['role'] == 'user' else '我'}：{c['text']}" for c in convos
        )
    else:
        convo_str = "（今天没有跟任何人说话）"

    ltm = state.get("long_term_memories", [])
    ltm_str = "\n".join(f"  - {m}" for m in ltm) if ltm else "  （还没有长期记忆）"

    prompt = SLEEP_PROMPT.format(
        name=state["name"],
        today_thoughts=thoughts_str,
        today_conversations=convo_str,
        long_term_memories=ltm_str,
    )

    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.8,
            max_completion_tokens=MAX_TOKENS,
            response_format={"type": "json_object"},
            extra_body={"thinking": THINKING},
        )
        result = parse_json_response(response.choices[0].message.content or "")
    except Exception as e:
        print(f"  [sleep error] {e}")
        state["is_sleeping"] = True
        save_state(state)
        return

    dream = result.get("dream", "一个模糊的梦")
    day_summary = result.get("day_summary", "平淡的一天")
    new_memories = result.get("memories_to_keep", [])
    forget = set(result.get("memories_to_forget", []))
    tomorrow_mood = result.get("tomorrow_mood", "平静")

    with open(DREAM_LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"\n{'='*40}\n")
        f.write(f"第 {state['days_lived'] + 1} 天 - {datetime.now().strftime('%Y-%m-%d')}\n")
        f.write(f"日总结：{day_summary}\n")
        f.write(f"梦境：{dream}\n")
        f.write(f"新记忆：{json.dumps(new_memories, ensure_ascii=False)}\n")
        if forget:
            f.write(f"遗忘：{json.dumps(list(forget), ensure_ascii=False)}\n")

    log_thought(f"💤 梦境：{dream}", "thought")
    print(f"  🌙 梦境：{dream}")
    print(f"  📝 日总结：{day_summary}")

    old_ltm = state.get("long_term_memories", [])
    kept_ltm = [m for m in old_ltm if m not in forget]
    kept_ltm.extend(new_memories)
    if len(kept_ltm) > 20:
        kept_ltm = kept_ltm[-20:]

    state["long_term_memories"] = kept_ltm
    state["day_summary"] = day_summary
    state["recent_thoughts"] = []
    state["conversation_history"] = []
    state["is_sleeping"] = True
    state["days_lived"] = state.get("days_lived", 0) + 1
    state["mood"] = tomorrow_mood

    save_state(state)
    print(f"  💤 已入睡（第 {state['days_lived']} 天结束）\n")


def do_wake(state):
    """Morning wake-up."""
    state["is_sleeping"] = False
    save_state(state)

    yesterday = state.get("day_summary")
    ltm = state.get("long_term_memories", [])

    print(f"  ☀️ 醒来了！第 {state['days_lived'] + 1} 天开始")
    if yesterday:
        print(f"  📖 昨天：{yesterday}")

    wake_context = ""
    if yesterday:
        wake_context += f"\n\n☀️ 你刚刚睡醒。昨天的记忆：{yesterday}"
    if ltm:
        wake_context += f"\n你的长期记忆：\n" + "\n".join(f"  - {m}" for m in ltm[-5:])
    wake_context += "\n（新的一天开始了，你的recent_thoughts是空的，像刚醒来脑子还没完全转过来）"

    return wake_context


def is_sleep_time():
    hour = datetime.now().hour
    if SLEEP_HOUR > WAKE_HOUR:
        return hour >= SLEEP_HOUR or hour < WAKE_HOUR
    return SLEEP_HOUR <= hour < WAKE_HOUR


def heartbeat(state):
    if is_sleep_time():
        if not state.get("is_sleeping"):
            do_sleep(state)
        else:
            print("  💤 (睡眠中...)")
        return

    wake_context = ""
    if state.get("is_sleeping"):
        wake_context = do_wake(state)

    pending_msgs = []
    while not user_messages.empty():
        try:
            pending_msgs.append(user_messages.get_nowait())
        except queue.Empty:
            break

    extra = wake_context
    if pending_msgs:
        for msg in pending_msgs:
            state.setdefault("conversation_history", []).append(
                {"role": "user", "text": msg, "at": datetime.now().isoformat()}
            )
            state["last_user_msg_at"] = datetime.now().isoformat()
            log_thought(msg, "user")
        extra += "\n\n⚡ 他刚刚对你说了话：\n" + "\n".join(f'  "{m}"' for m in pending_msgs)
        extra += "\n（你应该在内心想想这些话，然后决定要不要回应）"

    if not pending_msgs and not wake_context and detect_repetition(state):
        nudge = random.choice(RANDOM_NUDGES)
        extra += f"\n\n🎲 随机念头闪过：{nudge}"
        log_thought(nudge, "nudge")

    try:
        result = call_llm(state, extra)
        process_result(result, state)
    except Exception as e:
        print(f"  [error] {e}")


def input_listener():
    """Background thread that reads user input."""
    while True:
        try:
            msg = input()
            if msg.strip():
                user_messages.put(msg.strip())
                print(f"  📩 (收到，等下一次心跳时会处理)")
        except EOFError:
            break


def main():
    print("=" * 50)
    print("  alive-agent v0.3")
    print(f"  心跳间隔: {HEARTBEAT_INTERVAL}秒")
    print(f"  睡眠时间: {SLEEP_HOUR}:00 - {WAKE_HOUR}:00")
    print(f"  内心日志: {LOG_FILE}")
    print(f"  梦境日志: {DREAM_LOG_FILE}")
    print("  随时输入文字跟它说话，回车发送")
    print("=" * 50)
    print()

    state = load_state()
    for key in ["conversation_history", "long_term_memories"]:
        if key not in state:
            state[key] = []
    for key in ["is_sleeping", "days_lived", "day_summary"]:
        if key not in state:
            state[key] = False if key == "is_sleeping" else (0 if key == "days_lived" else None)
    save_state(state)

    listener = threading.Thread(target=input_listener, daemon=True)
    listener.start()

    try:
        while True:
            now = datetime.now().strftime("%H:%M:%S")
            print(f"[{now}] 💓 心跳 #{state['heartbeat_count'] + 1} | 情绪: {state['mood']}")
            heartbeat(state)
            print()
            time.sleep(HEARTBEAT_INTERVAL)
    except KeyboardInterrupt:
        print("\n agent 休眠了。")
        save_state(state)


if __name__ == "__main__":
    main()
