const fs = require('fs');
const path = require('path');

const REPO_ROOT = path.resolve(__dirname, '..');

const KB_FILES = [
  '00_АКТУАЛЬНЫЕ_УСЛОВИЯ_CALLTALK.md',
  'GEMINI.md',
  'SALES_KNOWLEDGE_BASE.md',
  'БАЗА_ОТРАБОТКИ_ВОЗРАЖЕНИЙ_И_FOLLOWUP_CALLTALK.md',
  'БИБЛИОТЕКА_КЕЙСОВ_CALLTALK.md',
  'РЕГЛАМЕНТ_КВАЛИФИКАЦИИ_И_ОБРАБОТКИ_ЛИДОВ_CALLTALK.md',
  'ИНСТРУКЦИЯ_КАЛЬКУЛЯТОР_ОКУПАЕМОСТИ.md',
  'ИНСТРУКЦИЯ_ПО_ХОЛОДНЫМ_ЦЕПОЧКАМ_CALLTALK.md',
  'КНИГА_КЛИЕНТОВ_И_ПРОДАЖ_CALLTALK.md',
  'РЕГЛАМЕНТ_АНАЛИЗА_ПОТЕНЦИАЛЬНОГО_КЛИЕНТА_CALLTALK.md',
  'РЕГЛАМЕНТ_ОБРАБОТКИ_ЛИДОВ_С_САЙТА_CALLTALK.md',
  'РЕГЛАМЕНТ_ТРАНСКРИБАЦИИ_И_АНАЛИЗА_ВСТРЕЧ_CALLTALK.md'
];

function loadKnowledgeBase() {
  const parts = [];
  const loadedFiles = [];

  // Загружаем основные markdown-файлы
  for (const relPath of KB_FILES) {
    const fullPath = path.join(REPO_ROOT, relPath);
    if (fs.existsSync(fullPath)) {
      try {
        const content = fs.readFileSync(fullPath, 'utf8');
        parts.push(`=== ФАЙЛ БАЗЫ ЗНАНИЙ: ${relPath} ===\n${content}\n`);
        loadedFiles.push({ file: relPath, size: content.length });
      } catch (err) {
        console.error(`Ошибка чтения ${relPath}:`, err.message);
      }
    } else {
      console.warn(`Файл не найден: ${relPath}`);
    }
  }

  // Загружаем реестр менеджеров, вырезая тяжелые base64 фотографии для экономии квоты токенов
  const managersPath = path.join(REPO_ROOT, 'templates/kp-v4/managers.json');
  if (fs.existsSync(managersPath)) {
    try {
      const rawMgrs = JSON.parse(fs.readFileSync(managersPath, 'utf8'));
      const cleanMgrs = {};
      for (const k in rawMgrs) {
        const { photo, ...meta } = rawMgrs[k];
        cleanMgrs[k] = meta;
      }
      const mgrsText = JSON.stringify(cleanMgrs, null, 2);
      parts.push(`=== РЕЕСТР МЕНЕДЖЕРОВ CALL-TALK ===\n${mgrsText}\n`);
      loadedFiles.push({ file: 'managers.json (clean)', size: mgrsText.length });
    } catch (e) {
      console.error('Ошибка загрузки реестра менеджеров:', e.message);
    }
  }

  const fullText = parts.join('\n');
  return {
    text: fullText,
    filesCount: loadedFiles.length,
    totalChars: fullText.length,
    loadedFiles
  };
}

module.exports = {
  loadKnowledgeBase,
  KB_FILES,
  REPO_ROOT
};
