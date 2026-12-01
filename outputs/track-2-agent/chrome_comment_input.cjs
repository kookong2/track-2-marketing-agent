const { join } = require('node:path');
const { createInterface } = require('node:readline');
const { setTimeout: wait } = require('node:timers/promises');

const failure = error => ({ status: 'error', error });

function isVideo(page, videoId) {
  const url = new URL(page.url());
  return url.origin === 'https://www.youtube.com' && url.pathname === '/watch' && url.searchParams.get('v') === videoId;
}

async function enterDraft(page, videoId, draft, typingDelay = 32) {
  if (!isVideo(page, videoId)) return failure('선택한 영상 페이지인지 확인할 수 없습니다.');

  const account = page.locator('ytd-masthead #avatar-btn').first();
  const signIn = page.getByRole('link', { name: /^(?:로그인|Sign in)$/i }).first();
  await account.or(signIn).first().waitFor({ timeout: 12000 }).catch(() => {});
  if (!await account.isVisible()) {
    if (await signIn.isVisible()) {
      return { status: 'login_required', message: '열린 유튜브1 창에서 로그인한 뒤 입력 테스트를 다시 눌러 주세요.' };
    }
    return failure('유튜브1의 로그인 상태를 확인하지 못했습니다. 열린 크롬 창을 확인해 주세요.');
  }

  const comments = page.locator('ytd-comments:visible').first();
  const placeholder = comments.locator('#simplebox-placeholder, #placeholder-area').filter({ visible: true }).first();
  const editor = comments.locator([
    'ytd-comments-header-renderer #contenteditable-root',
    'ytd-comment-simplebox-renderer #contenteditable-root',
    '#contenteditable-root[aria-label^="댓글 추가"]',
    '#contenteditable-root[aria-label^="Add a comment"]',
  ].join(', ')).filter({ visible: true }).first();
  try {
    if (!await editor.isVisible()) {
      await comments.evaluate(element => element.scrollIntoView({ block: 'start' }), undefined, { timeout: 8000 });
      await placeholder.click({ timeout: 12000 });
    }
    await editor.waitFor({ timeout: 5000 });
    if (!await editor.evaluate(element => element.isContentEditable)) {
      return failure('새 댓글을 입력할 수 있는 상태가 아닙니다.');
    }
    const existing = (await editor.innerText()).trim();
    if (existing === draft) return { status: 'entered' };
    if (existing) return failure('댓글 입력란에 작성 중인 내용이 있습니다. 열린 창에서 먼저 확인해 주세요.');
    await editor.focus();
    for (const { segment } of new Intl.Segmenter('ko', { granularity: 'grapheme' }).segment(draft)) {
      if (!isVideo(page, videoId) || !await editor.evaluate(element => document.activeElement === element, undefined, { timeout: 1000 })) {
        return failure('입력 중 영상이나 입력란이 바뀌어 중단했습니다.');
      }
      await page.keyboard.insertText(segment);
      if (typingDelay) await wait(typingDelay);
    }
    return (await editor.innerText()).trim() === draft
      ? { status: 'entered' }
      : failure('입력란의 내용이 초안과 다릅니다. 열린 크롬 창을 확인해 주세요.');
  } catch {
    return failure('이 영상의 댓글 입력란을 열지 못했습니다. 댓글 사용 가능 여부를 확인해 주세요.');
  }
}

async function run() {
  const lines = createInterface({ input: process.stdin });
  let context;
  let page;
  for await (const line of lines) {
    let result;
    try {
      const { video_id: videoId, draft } = JSON.parse(line);
      if (typeof videoId !== 'string' || !/^[A-Za-z0-9_-]{11}$/.test(videoId)
          || typeof draft !== 'string' || !draft.trim() || /[\r\n]/.test(draft) || Array.from(draft).length > 120) {
        result = failure('올바른 영상과 댓글 초안이 필요합니다.');
      } else {
        if (!context) {
          const { chromium } = require('playwright');
          const profile = join(process.env.LOCALAPPDATA, 'Track2MarketingAgent', 'Chrome', 'youtube1');
          context = await chromium.launchPersistentContext(profile, {
            channel: 'chrome', headless: false, chromiumSandbox: true, locale: 'ko-KR', viewport: null, timeout: 15000,
          });
          context.once('close', () => { context = undefined; page = undefined; });
        }
        if (!page || page.isClosed() || !isVideo(page, videoId)) {
          page = context.pages().find(candidate => isVideo(candidate, videoId))
            ?? context.pages().find(candidate => candidate.url() === 'about:blank') ?? await context.newPage();
          if (!isVideo(page, videoId)) {
            await page.goto(`https://www.youtube.com/watch?v=${videoId}&hl=ko`, { waitUntil: 'domcontentloaded', timeout: 15000 });
          }
        }
        await page.bringToFront();
        result = await enterDraft(page, videoId, draft);
      }
    } catch (error) {
      result = error.code === 'MODULE_NOT_FOUND'
        ? failure('크롬 입력 테스트에 필요한 Playwright를 찾지 못했습니다.')
        : failure('전용 크롬 창을 열지 못했습니다. 유튜브1 창이 이미 열려 있다면 닫고 다시 시도해 주세요.');
    }
    process.stdout.write(`${JSON.stringify(result)}\n`);
  }
  await context?.close();
}

if (require.main === module) run().catch(() => { process.exitCode = 1; });

module.exports = { enterDraft };
