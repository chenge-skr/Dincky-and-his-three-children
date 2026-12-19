import type { Gender, Lang } from "../prefs";

export type Mood = "idle" | "happy" | "thinking" | "encourage" | "celebrate" | "sleepy";

/** 一条话术：中文 / 英文、女声 / 男声两种语气。 */
type Line = { female: string; male: string };
type Talk = { zh: Line; en: Line };

function pick(talk: Talk, gender: Gender, lang: Lang): string {
  const line = lang === "en" ? talk.en : talk.zh;
  return gender === "male" ? line.male : line.female;
}

/** 开场问候 */
export function greeting(gender: Gender, lang: Lang): string {
  return pick(
    {
      zh: {
        female: "小主来啦～今天也一起加油！",
        male: "同学来啦，准备开始今天的学习吧！",
      },
      en: {
        female: "You're here~ Let's do our best today!",
        male: "Hey there, ready to learn something today?",
      },
    },
    gender,
    lang,
  );
}

/** 有错题到期时的提醒（带真实数量） */
export function dueReminder(count: number, gender: Gender, lang: Lang): string {
  return pick(
    {
      zh: {
        female: `有 ${count} 道题到期啦，趁热复习一下吧～`,
        male: `有 ${count} 道题该复习了，趁热打铁走一个！`,
      },
      en: {
        female: `${count} card${count === 1 ? "" : "s"} are due — let's review them~`,
        male: `${count} card${count === 1 ? "" : "s"} due. Let's knock them out!`,
      },
    },
    gender,
    lang,
  );
}

/** 完成今日目标的表扬 */
export function praise(gender: Gender, lang: Lang): string {
  return pick(
    {
      zh: {
        female: "今天的计划完成啦，你真的很棒，我为你骄傲～",
        male: "今日目标达成！漂亮，这波稳稳的。",
      },
      en: {
        female: "You finished today's plan! I'm so proud of you~",
        male: "Daily goal crushed. Nice work, that's solid.",
      },
    },
    gender,
    lang,
  );
}

/** 答对时的鼓励 */
export function onCorrect(gender: Gender, lang: Lang): string {
  return pick(
    {
      zh: {
        female: "答对啦！小主真厉害，继续保持这个势头～",
        male: "漂亮！答对了，就是这个状态。",
      },
      en: {
        female: "Correct! You're doing great, keep it up~",
        male: "Nailed it! That's the way.",
      },
    },
    gender,
    lang,
  );
}

/** 答错时的安慰（不打击） */
export function onWrong(gender: Gender, lang: Lang): string {
  return pick(
    {
      zh: {
        female: "没关系哦，错题是变强的路上最好的朋友，我们再试一次～",
        male: "没事，错一次就多会一点，回头它跑不掉了。",
      },
      en: {
        female: "It's okay~ mistakes are how we get stronger. Let's try again.",
        male: "No big deal. Now you know it — it won't escape next time.",
      },
    },
    gender,
    lang,
  );
}

/** 学习过久时的休息提醒 */
export function restHint(gender: Gender, lang: Lang): string {
  return pick(
    {
      zh: {
        female: "学了这么久啦，起来喝口水、伸个懒腰吧，我等你～",
        male: "学挺久了，起来动一动喝口水，别累着。",
      },
      en: {
        female: "You've been at it a while — grab some water and stretch, I'll wait~",
        male: "Long session. Stand up, stretch, get some water.",
      },
    },
    gender,
    lang,
  );
}

/** 点击桌宠时的回应 */
export function onPoke(gender: Gender, lang: Lang): string {
  return pick(
    {
      zh: {
        female: "嗯？小主找我呀，我一直都在哦～",
        male: "嗯？叫我呢？我一直在这儿。",
      },
      en: {
        female: "Hmm? You called me~ I'm always here.",
        male: "Yo, what's up? Right here.",
      },
    },
    gender,
    lang,
  );
}

/** 没有数据时的默认状态语 */
export function idleLine(gender: Gender, lang: Lang): string {
  return pick(
    {
      zh: {
        female: "我在这儿陪着你，随时可以开始～",
        male: "我就在这儿，随时开整。",
      },
      en: {
        female: "I'm here with you whenever you're ready~",
        male: "I'm right here. Whenever you're ready.",
      },
    },
    gender,
    lang,
  );
}

/** 心里话小窗的本地回应：按关键词匹配，稳定可复现。 */
export function respondToHeart(text: string, gender: Gender, lang: Lang): string {
  const t = text.toLowerCase();
  const has = (...words: string[]) => words.some((w) => t.includes(w));
  if (has("累", "tired", "倦", "疲惫")) {
    return pick(
      {
        zh: {
          female: "辛苦啦，累的时候休息不是偷懒，是为了走更远。先歇会儿，我陪着你～",
          male: "累了就歇，撑着不是本事。缓一缓再回来，我不走。",
        },
        en: {
          female: "You've worked hard. Resting isn't quitting — it's refueling. I'm here~",
          male: "Tired? Take a break. Rest, then come back. I'm not going anywhere.",
        },
      },
      gender,
      lang,
    );
  }
  if (has("难", "hard", "不会", "懂不了", "stuck", "难懂")) {
    return pick(
      {
        zh: {
          female: "觉得难很正常，说明你在学新东西。我们把它拆小一点，一小步一小步来～",
          male: "难才正常，说明在长本事。拆开来看，一步一步啃。",
        },
        en: {
          female: "Feeling stuck means you're learning something new. Let's break it down~",
          male: "Hard is normal — it means you're growing. Break it down, step by step.",
        },
      },
      gender,
      lang,
    );
  }
  if (has("烦", "焦虑", "压力", "anxious", "stress", "worried")) {
    return pick(
      {
        zh: {
          female: "深呼吸一下～一次只做一件事，眼前的这一步做好了就很棒。",
          male: "深呼吸，别想太远。把眼前这一步做好就够了。",
        },
        en: {
          female: "Take a breath~ one thing at a time. Doing the step in front of you is enough.",
          male: "Breathe. Don't look too far ahead. Just nail the next step.",
        },
      },
      gender,
      lang,
    );
  }
  if (has("棒", "开心", "高兴", "过了", "great", "happy", "passed")) {
    return onCorrect(gender, lang);
  }
  return pick(
    {
      zh: {
        female: "我在听呢，小主想说什么都可以告诉我～",
        male: "我在听，说说吧。",
      },
      en: {
        female: "I'm listening — tell me anything~",
        male: "I'm all ears. Go ahead.",
      },
    },
    gender,
    lang,
  );
}
