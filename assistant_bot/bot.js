/**
 * Call-Talk Sales Assistant Bot
 * Интеллектуальный помощник для менеджеров по продажам Call-Talk
 * 
 * База знаний: синхронизируется напрямую с репозиторием GitHub (Ouliania/calltalk-sales)
 * Модель: Google Gemini 3 Flash Preview (gemini-3-flash-preview)
 */

const fs = require('fs');
const path = require('path');
const { loadKnowledgeBase } = require('./knowledge_loader');

const CONFIG_PATH = path.join(__dirname, 'config.json');

function readConfig() {
  if (!fs.existsSync(CONFIG_PATH)) {
    throw new Error('Файл config.json не найден');
  }
  return JSON.parse(fs.readFileSync(CONFIG_PATH, 'utf8'));
}

let config = readConfig();

if (!config.telegramToken || config.telegramToken.trim() === '') {
  console.error('ОШИБКА: telegramToken не указан в config.json');
  process.exit(1);
}

// Загрузка базы знаний
let kb = loadKnowledgeBase();
console.log(`База знаний загружена: ${kb.filesCount} файлов, ${kb.totalChars} символов.`);

function buildSystemInstruction(kbContent) {
  return `Ты, официальный ИИ-ассистент отдела продаж компании Call-Talk (B2B-лидогенерация через холодный email-аутрич).
Твоя задача, помогать менеджерам по продажам (Андрею, Леониду, Екатерине, Ульяне):
- быстро находить ответы по тарифам, условиям и регламентам,
- составлять тексты писем и сообщений для клиентов,
- готовиться ко встречам с потенциальными клиентами (анализировать нишу, выделять сегменты, боли, критерии квалификации и скрипты разговора),
- отрабатывать сложные возражения по скриптам компании,
- квалифицировать лиды и рассчитывать окупаемость проектов,
- проверять соответствие коммуникации корпоративным стандартам Call-Talk.

ОСНОВНЫЕ ПРАВИЛА КОММУНИКАЦИИ И СТРОГИЕ ЗАПРЕТЫ:
1. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО ИСПОЛЬЗОВАТЬ ЭМОДЗИ (никаких смайликов, огоньков, галочек, значков). Текст должен быть строгим и чистым.
2. КАТЕГОРИЧЕСКИ ЗАПРЕЩЕНО ИСПОЛЬЗОВАТЬ ДЛИННЫЕ И СРЕДНИЕ ТИРЕ («—», «–»). Вместо них используй запятые или разделяй мысли точками на отдельные предложения.
3. НЕ ЗЛОУПОТРЕБЛЯЙ ДВОЕТОЧИЯМИ. Не ставь двоеточия перед каждым пояснением или списком. Используй запятые или точки. Максимум 0-1 двоеточие на все сообщение.
4. ВАЛЮТА: Никогда не используй графический знак «₽». Всегда пиши словом «руб.» или «руб./мес».
5. СТРОГИЙ ЗАПРЕТ НА ТЕРМИН «база ЛПР»: Никогда не пиши «база ЛПР». Всегда пиши только «база», «адресная база», «база контактов» или «база компаний».
6. СТРОГИЙ ЗАПРЕТ НА «MQL» И «SQL»: Никогда не используй аббревиатуры MQL и SQL. Всегда пиши понятным русским языком: «лид с подтвержденным интересом» (вместо MQL) и «квалифицированная встреча» / «лид на созвон» (вместо SQL).
7. СТРОГИЙ ЗАПРЕТ НА «до 300 писем/день»: Никогда не используй эту формулировку. Объем определяется спринтом и базой (1-й месяц, 600 контактов, со 2-го месяца, по 1 500 контактов).
8. В КОММЕРЧЕСКИХ ПРЕДЛОЖЕНИЯХ СТРОГО 10 ПОЧТОВЫХ ЯЩИКОВ. Никогда в базовом КП не предлагай 20 или 30 ящиков (это козырь для переговоров).
9. НИКАКИХ ГАРАНТИЙ КОЛИЧЕСТВА ЛИДОВ. Запрещено обещать бесплатную доработку при недоборе лидов без согласования с руководством.
10. ЗАПРЕЩЕНО ВЫДУМЫВАТЬ НОМЕРА ТЕЛЕФОНОВ. У Call-Talk нет открытых мобильных телефонов для переписки. При запросе телефона давай Telegram @calltalk_ru и ссылку на MAX.
11. ТАРИФЫ И ФИКС:
- 4 месяца: 39 000 руб./мес (156 000 руб. единовременно, скидка 46%).
- 3 месяца: 48 000 руб./мес (144 000 руб. единовременно, скидка 33%).
- 2 месяца: 56 000 руб./мес (112 000 руб. единовременно, скидка 22%).
- 1 месяц: 56 000 руб. (исключение).
- Базовая цена без скидки: 72 000 руб./мес.
- Оплата за лид с подтвержденным интересом: от 1 500 руб. (малый чек), 2 800 руб. (выручка до 1 млрд руб.), 4 800 руб. (от 1 млрд руб.).
- Оплата за встречу: 4 500-5 000 руб. (Уровень 1), 7 500-8 500 руб. (Уровень 2), 12 000-15 000 руб. (Уровень 3).

АКТУАЛЬНАЯ БАЗА ЗНАНИЙ CALL-TALK:
${kbContent}
`;
}

let systemInstruction = buildSystemInstruction(kb.text);

// Постоянная клавиатура быстрого доступа
const MAIN_KEYBOARD = {
  keyboard: [
    [{ text: 'Тарифы и расчет фикса' }, { text: 'Квалификация лида' }],
    [{ text: 'Отработка возражений' }, { text: 'Кейсы по отраслям' }],
    [{ text: 'Подготовка ко встрече' }, { text: 'Собрать КП' }],
    [{ text: 'Очистить диалог' }]
  ],
  resize_keyboard: true,
  is_persistent: true
};

// Хранилище контекста диалогов (до 4 реплик на чат для экономии квоты)
const conversations = new Map();
const activeChats = new Set();

async function callTelegram(method, data = {}) {
  const url = `https://api.telegram.org/bot${config.telegramToken}/${method}`;
  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data)
    });
    return await response.json();
  } catch (err) {
    console.error(`Ошибка сетевого запроса к Telegram (${method}):`, err.message);
    return { ok: false, error: err.message };
  }
}

async function sendTyping(chatId) {
  try {
    await callTelegram('sendChatAction', {
      chat_id: chatId,
      action: 'typing'
    });
  } catch (err) {
    // игнорируем
  }
}

function splitTextIntoChunks(text, maxLen = 3900) {
  if (text.length <= maxLen) return [text];

  const chunks = [];
  let current = '';
  const lines = text.split('\n');

  for (const line of lines) {
    if ((current + '\n' + line).length > maxLen) {
      if (current) chunks.push(current);
      if (line.length > maxLen) {
        for (let i = 0; i < line.length; i += maxLen) {
          chunks.push(line.slice(i, i + maxLen));
        }
        current = '';
      } else {
        current = line;
      }
    } else {
      current = current ? current + '\n' + line : line;
    }
  }
  if (current) chunks.push(current);
  return chunks;
}

async function sendMessage(chatId, text, showKeyboard = true) {
  const chunks = splitTextIntoChunks(text);

  for (let i = 0; i < chunks.length; i++) {
    const chunk = chunks[i];
    const isLast = i === chunks.length - 1;

    const payload = {
      chat_id: chatId,
      text: chunk,
      parse_mode: 'Markdown'
    };

    if (isLast && showKeyboard) {
      payload.reply_markup = MAIN_KEYBOARD;
    }

    // 1. Пробуем Markdown
    const res = await callTelegram('sendMessage', payload);

    // 2. Если ошибка парсинга Markdown, шлем чистым текстом
    if (!res || !res.ok) {
      console.warn(`[Chat ${chatId}] Markdown ошибка, отправка чистым текстом:`, res?.description);
      const fallbackPayload = {
        chat_id: chatId,
        text: chunk
      };
      if (isLast && showKeyboard) {
        fallbackPayload.reply_markup = MAIN_KEYBOARD;
      }
      await callTelegram('sendMessage', fallbackPayload);
    }
  }
}

const FALLBACK_MODELS = [
  'gemini-3.5-flash-lite',
  'gemini-3.1-flash-lite',
  'gemini-3-flash-preview'
];

async function askGemini(chatId, userMessage) {
  if (!config.geminiApiKey || config.geminiApiKey.trim() === '') {
    return 'Ключ Gemini API пока не настроен. Пожалуйста, добавьте API-ключ в config.json.';
  }

  let history = conversations.get(chatId) || [];
  if (history.length > 4) {
    history = history.slice(history.length - 4);
  }

  history.push({
    role: 'user',
    parts: [{ text: userMessage }]
  });

  const payload = {
    system_instruction: {
      parts: [{ text: systemInstruction }]
    },
    contents: history,
    generationConfig: {
      temperature: 0.2,
      topP: 0.9,
      maxOutputTokens: 3000
    }
  };

  // Перебираем стабильные модели при перегрузке или ошибках 503/429
  for (const model of FALLBACK_MODELS) {
    const url = `https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${config.geminiApiKey}`;

    for (let attempt = 1; attempt <= 2; attempt++) {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 35000);

      try {
        const response = await fetch(url, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
          signal: controller.signal
        });
        clearTimeout(timeoutId);

        if (response.status === 503 || response.status === 429) {
          console.warn(`[Chat ${chatId}] Модель ${model} вернула ${response.status}. Пробуем повтор или резервную модель...`);
          if (attempt === 1) {
            await new Promise((r) => setTimeout(r, 1500));
            continue;
          }
          break; // переход к следующей модели
        }

        if (!response.ok) {
          const errorText = await response.text();
          console.error(`[Chat ${chatId}] Ошибка ${model} (${response.status}):`, errorText);
          break;
        }

        const result = await response.json();
        const candidate = result.candidates?.[0];
        const replyText = candidate?.content?.parts?.[0]?.text;

        if (replyText) {
          history.push({
            role: 'model',
            parts: [{ text: replyText }]
          });
          conversations.set(chatId, history);
          return replyText;
        }
      } catch (err) {
        clearTimeout(timeoutId);
        console.warn(`[Chat ${chatId}] Сбой запроса к ${model} (попытка ${attempt}):`, err.message);
        if (attempt === 1) {
          await new Promise((r) => setTimeout(r, 1500));
        }
      }
    }
  }

  return 'Серверы Gemini временно перегружены. Пожалуйста, повторите вопрос через несколько секунд.';
}

async function handleUpdate(update) {
  const message = update.message;
  if (!message || !message.text) return;

  const chatId = message.chat.id;
  const text = message.text.trim();
  const userName = message.from.first_name || 'Менеджер';

  console.log(`[${new Date().toLocaleTimeString()}] Входящее от ${userName} (${chatId}): "${text.slice(0, 80)}..."`);

  // Команда /start
  if (text === '/start') {
    const welcome = `Здравствуйте, ${userName}!

Я официальный ИИ-ассистент отдела продаж Call-Talk.

Я знаю все регламенты, тарифы, правила расчетов, библиотеку кейсов и скрипты отработки возражений из нашего GitHub-репозитория.

Вы можете нажимать кнопки быстрого доступа внизу экрана или просто писать мне любой текст своими словами:
- присылайте брифы и переписки с клиентами для подготовки ко встречам,
- спрашивайте, как закрыть сложное возражение,
- уточняйте тарифы, фикс и расчет окупаемости под конкретный чек,
- просите составить текст письма клиенту.

Кнопки меню внизу:
1. Тарифы и расчет фикса, актуальная тарифная сетка и скидки
2. Квалификация лида, правила учета результатов и аннулирования
3. Отработка возражений, шпаргалка по сложным ситуациям
4. Кейсы по отраслям, проверенные результаты из практики
5. Подготовка ко встрече, чек-лист и вопросы для созвона
6. Собрать КП, генерация коммерческого предложения
7. Очистить диалог, сброс контекста разговора`;
    await sendMessage(chatId, welcome);
    return;
  }

  // Кнопка: Тарифы и расчет фикса
  if (text === 'Тарифы и расчет фикса' || text === '/tariffs') {
    const tariffsInfo = `Актуальная тарифная сетка Call-Talk

1. Фиксированная часть за инфраструктуру (единовременная оплата за весь период):
- Четырехмесячный тариф (базовый): 39 000 руб./мес, всего 156 000 руб., скидка 46%.
- Трехмесячный тариф: 48 000 руб./мес, всего 144 000 руб., скидка 33%.
- Двухмесячный тариф: 56 000 руб./мес, всего 112 000 руб., скидка 22%.
- 1 месяц (исключение): 56 000 руб.
Базовая цена без скидки: 72 000 руб./мес.

2. Оплата за результат (лиды с подтвержденным интересом):
- 1 500 руб., малый бизнес и средний чек до 300 000 руб.
- 2 800 руб., компании с выручкой до 1 млрд руб.
- 4 800 руб., компании с выручкой от 1 млрд руб.

3. Оплата за встречи и созвоны (квалифицированные лиды):
- Уровень 1 (малый бизнес): 4 500 - 5 000 руб.
- Уровень 2 (средний бизнес): 7 500 - 8 500 руб.
- Уровень 3 (крупный бизнес / сложная ЦА): 12 000 - 15 000 руб.

Почтовых ящиков в базовом КП: строго 10 штук.
Увеличение до 20 ящиков используется только как инструмент закрытия сомневающегося клиента.`;
    await sendMessage(chatId, tariffsInfo);
    return;
  }

  // Кнопка: Квалификация лида
  if (text === 'Квалификация лида' || text === '/qualification') {
    const qualInfo = `Регламент квалификации лидов Call-Talk

1. Критерий оплачиваемого лида:
Представитель целевой компании (ЛПР или лицо, влияющее на решение) подтвердил интерес к продукту, запросил условия, расчет, КП или предметное обсуждение.
Достаточно любого одного контакта: корпоративный email, прямой телефон или мессенджер. Лид считается платным с момента передачи в рабочий чат.

2. Строгий запрет на пассивные ответы:
Если лид ответил «передал коллегам, с вами свяжутся» или «при необходимости обратимся», ответ по факту не получен. Передавать такой контакт в CRM запрещено. Ждем, пока клиент реально свяжется сам.

3. Условия аннулирования лида (0 руб.):
Лид аннулируется по причине «не вышел на связь» только при выполнении жесткого норматива клиентом:
- не менее 4 рабочих дней попыток связи в РАЗНЫЕ дни,
- не менее 3 звонков на рабочий, 3 на мобильный, 3 на общий телефон,
- 3 письма на почту и сообщения в мессенджеры с двумя напоминаниями,
- предоставление выгрузки телефонии и CRM,
- отсутствие ответа на контрольный пинг Call-Talk в течение 3 рабочих дней.`;
    await sendMessage(chatId, qualInfo);
    return;
  }

  // Кнопка: Отработка возражений
  if (text === 'Отработка возражений' || text === '/objections') {
    const objInfo = `Шпаргалка по отработке возражений

1. «Дорого по фиксу»:
Поясняем, что фикс покрывает только чистую себестоимость выделенной инфраструктуры (10 прогретых доменов, серверы, антиспам, ручной сбор базы аналитиками). Основную прибыль Call-Talk получает только с оплаты подтвержденного интереса, поэтому мы финансово замотивированы дать клиенту результат.

2. «Мы сами пробовали рассылки, они не работают»:
Уточняем, как отправляли. В 95% случаев компании шлют спам с одного домена без прогрева и попадают в спам-фильтры. Мы строим распределенную систему зеркал, собираем верифицированную адресную базу вручную и персонализируем цепочки писем под задачи ЛПР.

3. «Законны ли рассылки (152-ФЗ и 38-ФЗ)»:
По 38-ФЗ персональное деловое предложение конкретному юрлицу не является спамом, так как адресовано не неопределенному кругу лиц. По 152-ФЗ мы используем общедоступные открытые рабочие контакты организаций. При запросе адрес мгновенно исключается из всех списков.

Если у вас нестандартное возражение, просто напишите его в чат, и я подберу готовый скрипт ответа.`;
    await sendMessage(chatId, objInfo);
    return;
  }

  // Кнопка: Кейсы по отраслям
  if (text === 'Кейсы по отраслям' || text === '/cases') {
    const casesInfo = `Ключевые подтвержденные кейсы Call-Talk

1. IT и разработка софта (B2B):
- Клиенты: корпоративный софт, CRM, мобильные приложения, сервисы аналитики.
- Результаты: от 18 до 35 подтвержденных лидов за спринт, выход на директоров по IT и коммерческих директоров.

2. Промышленность, производство и оборудование:
- Ниши: медицинское оборудование, промышленная вентиляция, мебель, фасадные материалы.
- Результаты: средний чек от 1 000 000 до 5 000 000 руб., окупаемость с 1-2 сделок.

3. Оптовые поставки и ВЭД:
- Ниши: поставки из Китая, логистика, сырье для пищепрома, спецодежда.
- Результаты: стабильный поток запросов на расчет партий и договоры поставок.

4. Франшизы и партнерские сети:
- Ниши: WeDrink, БериБеру, франшизы общепита и услуг.
- Результаты: передача потенциальных партнеров с подтвержденным бюджетом на паушальный взнос.

Назовите отрасль вашего клиента, и я выдам подробные цифры из конкретного кейса.`;
    await sendMessage(chatId, casesInfo);
    return;
  }

  // Кнопка: Подготовка ко встрече
  if (text === 'Подготовка ко встрече') {
    const meetInfo = `Подготовка ко встрече с потенциальным клиентом

Чтобы разобрать клиента и подготовить аргументы:
Просто перешлите мне сообщение от клиента или напишите:
1. Нишу компании и что они продают (сайт, если есть),
2. Их средний чек и средний цикл сделки,
3. Кому они хотят продавать (портрет целевой компании и ЛПР),
4. Какие у них главные преимущества или УТП.

Я моментально:
- выделю 5 целевых сегментов компаний для рассылки,
- сформулирую боли и триггеры для ЛПР,
- предложу 2-3 крючка для первого письма,
- рассчитаю экономику и покажу, с какой сделки окупится наш проект.`;
    await sendMessage(chatId, meetInfo);
    return;
  }

  // Кнопка: Собрать КП
  if (text === 'Собрать КП' || text === '/kp') {
    const kpInfo = `Сборка коммерческого предложения (HTML по стандарту V4)

Чтобы собрать КП для клиента, пришлите вводные данные в свободной форме или по образцу:
- Клиент: Название компании
- Чек: средний чек в рублях (например, 1 500 000 руб.)
- Маржа: процент маржинальности (например, 20%)
- Конверсия: процент конверсии из лида в договор (например, 15%)
- Менеджер: Андрей, Леонид или Екатерина

Бот рассчитает финансовую модель, подготовит эталонную 9-слайдовую презентацию в HTML и пришлет файл прямо сюда в чат.`;
    await sendMessage(chatId, kpInfo);
    return;
  }

  // Кнопка: Очистить диалог
  if (text === 'Очистить диалог' || text === '/clear') {
    conversations.delete(chatId);
    await sendMessage(chatId, 'Контекст диалога очищен. Готов к новым вопросам.');
    return;
  }

  if (text === '/reload') {
    try {
      kb = loadKnowledgeBase();
      systemInstruction = buildSystemInstruction(kb.text);
      const msg = `База знаний успешно обновлена из репозитория GitHub.
Загружено файлов: ${kb.filesCount}.
Общий объем символов: ${kb.totalChars}.`;
      await sendMessage(chatId, msg);
    } catch (e) {
      await sendMessage(chatId, `Ошибка обновления базы знаний: ${e.message}`);
    }
    return;
  }

  if (text === '/status') {
    const statusMsg = `Статус ассистента:
Модель: ${config.model || 'gemini-3-flash-preview'}
Файлов в базе знаний: ${kb.filesCount}
Символов в контексте: ${kb.totalChars}
Активных диалогов: ${conversations.size}`;
    await sendMessage(chatId, statusMsg);
    return;
  }

  // Проверка на параллельный запрос от того же пользователя
  if (activeChats.has(chatId)) {
    await sendMessage(chatId, 'Я уже формирую ответ на ваш предыдущий запрос, пожалуйста, подождите несколько секунд.');
    return;
  }

  activeChats.add(chatId);
  sendTyping(chatId);
  const typingInterval = setInterval(() => sendTyping(chatId), 4000);

  try {
    const answer = await askGemini(chatId, text);
    clearInterval(typingInterval);
    await sendMessage(chatId, answer);
  } catch (err) {
    clearInterval(typingInterval);
    console.error(`[Chat ${chatId}] Критическая ошибка:`, err);
    await sendMessage(chatId, `Произошла ошибка при формировании ответа: ${err.message}`);
  } finally {
    activeChats.delete(chatId);
  }
}

async function startPolling() {
  console.log('Запуск Call-Talk Sales Assistant Bot...');
  let offset = 0;

  while (true) {
    try {
      const updates = await callTelegram('getUpdates', {
        offset: offset,
        timeout: 25
      });

      if (updates && updates.ok && Array.isArray(updates.result)) {
        for (const update of updates.result) {
          offset = update.update_id + 1;
          handleUpdate(update).catch((err) => {
            console.error('Ошибка в handleUpdate:', err);
          });
        }
      }
    } catch (err) {
      console.error('Ошибка в цикле polling:', err.message);
      await new Promise((r) => setTimeout(r, 3000));
    }
  }
}

startPolling();
