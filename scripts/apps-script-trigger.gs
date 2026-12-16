/**
 * 每天 08:00 左右準時觸發「每日早報」workflow（Google Apps Script，免費、不用另開帳號）。
 * GitHub 自己的排程常延遲好幾小時，這支只負責「準時按下 Run workflow」，內容和寄送都在 GitHub Actions 裡做。
 *
 * 設定步驟見 docs/brief-redesign-plan.md 第 5 節：
 *   1. script.google.com 新增專案，貼上這整個檔案
 *   2. 專案設定 → 指令碼屬性 → 新增 GITHUB_TOKEN（只給 Podcast-digest 一個 repo、Actions 讀寫權限的 fine-grained token）
 *   3. 執行一次 setup()，授權後就會每天 07:50–08:10 之間觸發
 *   4. 想先測試就執行 runNow()
 */

const OWNER = 'RealPapaya';
const REPO = 'podcast-digest';
const WORKFLOW = 'morning-brief.yml';

function runNow() {
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!token) throw new Error('請先在指令碼屬性加 GITHUB_TOKEN');
  const resp = UrlFetchApp.fetch(
    `https://api.github.com/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/dispatches`,
    {
      method: 'post',
      contentType: 'application/json',
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
      },
      payload: JSON.stringify({ ref: 'main' }),
      muteHttpExceptions: true,
    }
  );
  // 204 = 已觸發；其他狀態碼 Apps Script 會在執行紀錄留下，失敗時 Google 也會寄信通知
  if (resp.getResponseCode() !== 204) {
    throw new Error(`觸發失敗 HTTP ${resp.getResponseCode()}: ${resp.getContentText().slice(0, 200)}`);
  }
}

function setup() {
  ScriptApp.getProjectTriggers().forEach((t) => ScriptApp.deleteTrigger(t));
  // nearMinute 會在指定時間前後約 15 分鐘內執行
  ScriptApp.newTrigger('runNow').timeBased().atHour(8).nearMinute(0).everyDays(1)
    .inTimezone('Asia/Taipei').create();
}
