const { join } = require('node:path');
const { execFile, spawn } = require('node:child_process');
const { randomBytes } = require('node:crypto');
const { once } = require('node:events');
const { existsSync } = require('node:fs');
const { createInterface } = require('node:readline');
const { setTimeout: wait } = require('node:timers/promises');
const { pathToFileURL } = require('node:url');
const { promisify } = require('node:util');

const failure = error => ({ status: 'error', error });
const rejectPublication = error => ({ status: 'rejected', error });
const profiles = new Map([['youtube1', '유튜브1'], ['youtube2', '유튜브2'], ['youtube3', '유튜브3']]);
const pickerUrl = pathToFileURL(join(__dirname, '..', 'track-2-prototype', 'chrome-account.html')).href;
const runWindowHelper = promisify(execFile);

async function showChromeWindow(page) {
  await page.bringToFront();
  const python = process.env.TRACK2_PYTHON_EXE;
  if (process.platform !== 'win32' || !python) return false;

  const marker = `Track2Chrome-${randomBytes(16).toString('hex')}`;
  const title = await page.evaluate(value => {
    const previous = document.title;
    document.title = value;
    return previous;
  }, marker).catch(() => null);
  if (title === null) return false;
  try {
    await runWindowHelper(python, ['-B', join(__dirname, 'chrome_comment_input.py'), marker], {
      windowsHide: true, timeout: 2500,
    });
    return true;
  } catch {
    return false;
  } finally {
    await page.evaluate(({ marker, title }) => {
      if (document.title === marker) document.title = title;
    }, { marker, title }).catch(() => {});
  }
}

async function openLoginChrome(directory) {
  const executable = [process.env.ProgramFiles, process.env['ProgramFiles(x86)'], process.env.LOCALAPPDATA]
    .filter(Boolean)
    .map(folder => join(folder, 'Google', 'Chrome', 'Application', 'chrome.exe'))
    .find(existsSync);
  if (!executable) throw Object.assign(new Error('Google Chrome을 찾지 못했습니다.'), { code: 'CHROME_NOT_FOUND' });

  const browser = spawn(executable, [
    `--user-data-dir=${directory}`, '--new-window', '--disable-background-mode', 'https://www.youtube.com/?hl=ko',
  ], { detached: true, stdio: 'ignore' });
  await once(browser, 'spawn');
  browser.unref();
  return browser;
}

async function chooseProfile(page) {
  try {
    await page.goto(pickerUrl, { waitUntil: 'domcontentloaded', timeout: 10000 });
    const choice = await page.waitForFunction(() => document.body?.dataset.profileChoice, null, { timeout: 90000 });
    const profile = await choice.jsonValue();
    return page.url() === pickerUrl && profiles.has(profile) ? profile : null;
  } catch (error) {
    if (page.isClosed() || error.name === 'TimeoutError') return null;
    throw error;
  }
}

function isVideo(page, videoId) {
  const url = new URL(page.url());
  return url.origin === 'https://www.youtube.com' && url.pathname === '/watch' && url.searchParams.get('v') === videoId;
}

function commentEditor(comments) {
  return comments.locator([
    'ytd-comments-header-renderer #contenteditable-root',
    'ytd-comment-simplebox-renderer #contenteditable-root',
    '#contenteditable-root[aria-label^="댓글 추가"]',
    '#contenteditable-root[aria-label^="Add a comment"]',
  ].join(', ')).filter({ visible: true }).first();
}

async function accountImage(page) {
  const image = await page.locator('ytd-masthead #avatar-btn img').first()
    .getAttribute('src', { timeout: 2000 }).catch(() => null);
  return image?.split(/[=?]/)[0];
}

function matchingCommentLinks({ videoId, draft, account, previous }) {
  const clean = text => text.replace(/\s+/g, ' ').trim();
  const links = [];
  for (const thread of document.querySelectorAll('ytd-comment-thread-renderer')) {
    const comment = thread.querySelector('ytd-comment-view-model, ytd-comment-renderer');
    const content = comment?.querySelector('#content-text');
    if (!content || clean(content.innerText) !== clean(draft)) continue;
    if (account && comment.querySelector('#author-thumbnail img')?.src.split(/[=?]/)[0] !== account) continue;
    for (const link of comment.querySelectorAll('a[href*="lc="]')) {
      const url = new URL(link.href);
      const commentId = url.searchParams.get('lc');
      if (url.origin !== 'https://www.youtube.com' || url.pathname !== '/watch'
          || url.searchParams.get('v') !== videoId || !commentId) continue;
      const permalink = `https://www.youtube.com/watch?v=${videoId}&lc=${encodeURIComponent(commentId)}`;
      if (previous && !previous.includes(permalink)) return permalink;
      links.push(permalink);
      break;
    }
  }
  return previous ? null : links;
}

async function finishPublication(page, videoId, url) {
  await wait(750);
  if (!page.isClosed() && isVideo(page, videoId)) await page.close().catch(() => {});
  return { status: 'published', url };
}

async function publishDraft(page, videoId, draft, account) {
  if (!account || page.isClosed() || !isVideo(page, videoId) || await accountImage(page) !== account) {
    return rejectPublication('입력한 영상이나 로그인 계정이 바뀌었습니다. 초안을 다시 입력해 주세요.');
  }
  const match = { videoId, draft };
  let sent = false;
  try {
    const previous = await page.evaluate(matchingCommentLinks, match);
    if (previous.length) {
      const [existing] = await page.evaluate(matchingCommentLinks, { ...match, account });
      if (existing) return await finishPublication(page, videoId, existing);
    }
    const comments = page.locator('ytd-comments:visible').first();
    const editor = commentEditor(comments);
    const submit = comments.locator('ytd-comments-header-renderer button#submit-button, ytd-comments-header-renderer #submit-button button')
      .filter({ visible: true }).first();
    if (!await editor.isVisible() || (await editor.innerText()).trim() !== draft
        || !await submit.isVisible() || !await submit.isEnabled()) {
      return rejectPublication('댓글 입력란이나 게시 버튼을 확인할 수 없습니다. 크롬에서 초안을 확인해 주세요.');
    }
    if (!isVideo(page, videoId) || await accountImage(page) !== account) {
      return rejectPublication('입력한 영상이나 로그인 계정이 바뀌었습니다. 초안을 다시 입력해 주세요.');
    }
    if (!isVideo(page, videoId) || (await editor.innerText({ timeout: 1000 })).trim() !== draft) {
      return rejectPublication('댓글 입력 내용이 바뀌었습니다. 초안을 다시 입력해 주세요.');
    }
    sent = true;
    // A click can time out after reaching YouTube. Keep checking for its receipt.
    await submit.click({ timeout: 4000 }).catch(() => {});
    const deadline = Date.now() + 24000;
    while (!page.isClosed() && isVideo(page, videoId) && Date.now() < deadline) {
      const url = await page.evaluate(matchingCommentLinks, { ...match, previous }).catch(() => null);
      if (url) return await finishPublication(page, videoId, url);
      await wait(300);
    }
  } catch {
    if (!sent) return rejectPublication('게시 전에 댓글 창을 확인하지 못했습니다.');
  }
  return { status: 'unknown', error: '실제 게시를 확인하지 못했습니다. 유튜브에서 댓글이 보이는지 확인해 주세요.' };
}

async function captureFailure(page, videoId) {
  if (!page || page.isClosed() || !isVideo(page, videoId)) return;
  for (const selector of [
    'ytd-comments:visible ytd-comments-header-renderer:visible',
    'ytd-comments:visible ytd-message-renderer:visible',
    '#player:visible, ytd-player-error-message-renderer:visible',
  ]) {
    const region = page.locator(selector).first();
    if (!await region.isVisible().catch(() => false)) continue;
    const image = await region.screenshot({ type: 'png', timeout: 2500, scale: 'css' }).catch(() => null);
    if (image && image.length <= 1024 * 1024 && !page.isClosed() && isVideo(page, videoId)) {
      return image.toString('base64');
    }
  }
}

async function enterDraft(page, videoId, draft, typingDelay = 32, profileLabel = '유튜브1', onTyping = () => {}) {
  if (!isVideo(page, videoId)) return failure('선택한 영상 페이지인지 확인할 수 없습니다.');

  const account = page.locator('ytd-masthead #avatar-btn').first();
  const signIn = page.getByRole('link', { name: /^(?:로그인|Sign in)$/i }).first();
  await account.or(signIn).first().waitFor({ timeout: 12000 }).catch(() => {});
  if (!await account.isVisible()) {
    if (await signIn.isVisible()) {
      return { status: 'login_required', message: `${profileLabel}에 먼저 로그인해 주세요. 최초 연결은 과제용 로그인 창에서 진행합니다.` };
    }
    return failure(`${profileLabel}의 로그인 상태를 확인하지 못했습니다. 열린 크롬 창을 확인해 주세요.`);
  }

  const comments = page.locator('ytd-comments:visible').first();
  const placeholder = comments.locator('#simplebox-placeholder, #placeholder-area').filter({ visible: true }).first();
  const editor = commentEditor(comments);
  let typing = false;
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
    typing = true;
    onTyping();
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
    return failure(typing ? '댓글을 입력하는 중에 크롬에서 입력란을 확인할 수 없게 되었습니다.'
      : '이 영상의 댓글 입력란을 열지 못했습니다. 댓글 사용 가능 여부를 확인해 주세요.');
  }
}

async function run() {
  const lines = createInterface({ input: process.stdin });
  const chromeRoot = process.env.TRACK2_CHROME_ROOT ?? join(process.env.LOCALAPPDATA, 'Track2MarketingAgent', 'Chrome');
  const contexts = new Map();
  const managedPages = new WeakSet();
  const loginWindows = new Map();
  let pendingLogin;
  let pendingPost;
  let picker;
  let stopping = false;
  const closeBrowsers = () => Promise.allSettled([picker?.close(), ...Array.from(contexts.values(), context => context.close())]);
  const loginRunning = profile => {
    const browser = loginWindows.get(profile);
    return browser?.exitCode === null && browser.signalCode === null;
  };
  const requestLogin = async (profile, directory, videoId, draft) => {
    if (!loginRunning(profile)) loginWindows.set(profile, await openLoginChrome(directory));
    pendingLogin = { profile, videoId, draft };
    const label = profiles.get(profile);
    return { status: 'login_opened', profile: label,
      message: `${label} 로그인용 크롬 창에서 로그인한 뒤 그 창을 닫고 앱의 로그인 후 계속을 눌러 주세요.` };
  };
  lines.once('close', () => {
    stopping = true;
    void closeBrowsers();
  });
  const respond = result => process.stdout.write(`${JSON.stringify(result)}\n`);
  for await (const line of lines) {
    let result, failedPage, videoId, label;
    try {
      const { video_id, draft, resume = false, publish = false } = JSON.parse(line);
      videoId = video_id;
      if (typeof videoId !== 'string' || !/^[A-Za-z0-9_-]{11}$/.test(videoId)
          || typeof draft !== 'string' || !draft.trim() || /[\r\n]/.test(draft) || Array.from(draft).length > 120
          || typeof resume !== 'boolean' || typeof publish !== 'boolean') {
        result = failure('올바른 영상과 댓글 초안이 필요합니다.');
      } else if (publish) {
        if (pendingPost?.videoId !== videoId || pendingPost?.draft !== draft) {
          result = rejectPublication('게시할 초안을 크롬에 다시 입력해 주세요.');
        } else {
          const { page, account } = pendingPost;
          failedPage = page;
          pendingPost = undefined;
          result = await publishDraft(page, videoId, draft, account);
          if (result.status === 'published' && page.isClosed() && !page.context().pages().length) {
            await page.context().close().catch(() => {});
          }
        }
      } else if (resume && (pendingLogin?.videoId !== videoId || pendingLogin?.draft !== draft)) {
        result = failure('진행 중인 로그인 연결이 없습니다. 댓글 달기에서 계정을 다시 골라 주세요.');
      } else {
        pendingPost = undefined;
        const { chromium } = require('playwright');
        const options = { channel: 'chrome', headless: false, chromiumSandbox: true, timeout: 15000 };
        let profile = pendingLogin?.profile;
        if (!resume) {
          pendingLogin = undefined;
          try {
            picker = await chromium.launch({ ...options, args: ['--window-size=580,560'] });
            if (stopping) break;
            const pickerPage = await picker.newPage({ viewport: null, locale: 'ko-KR' });
            await showChromeWindow(pickerPage);
            profile = await chooseProfile(pickerPage);
          } finally {
            await picker?.close().catch(() => {});
            picker = undefined;
          }
        }
        if (stopping) break;
        if (!profile) {
          result = { status: 'canceled', message: '계정 선택을 취소했습니다. 다시 열려면 댓글 달기를 눌러 주세요.' };
        } else {
          label = profiles.get(profile);
          respond({ progress: 'opening_video', profile: label });
          const directory = join(chromeRoot, profile);
          if (loginRunning(profile) || !existsSync(join(directory, 'Local State'))) {
            result = await requestLogin(profile, directory, videoId, draft);
          } else {
            let context = contexts.get(profile);
            let page;
            if (!context) {
              context = await chromium.launchPersistentContext(directory, { ...options, locale: 'ko-KR', viewport: null });
              contexts.set(profile, context);
              context.once('close', () => contexts.delete(profile));
              const opened = context.pages();
              if (opened.length === 1 && opened[0].url() === 'about:blank') page = opened[0];
            }
            if (stopping) break;
            page ??= context.pages().find(candidate => managedPages.has(candidate) && isVideo(candidate, videoId))
              ?? await context.newPage();
            failedPage = page;
            managedPages.add(page);
            const shown = await showChromeWindow(page);
            if (!isVideo(page, videoId)) {
              await page.goto(`https://www.youtube.com/watch?v=${videoId}&hl=ko`, { waitUntil: 'domcontentloaded', timeout: 15000 });
            }
            if (!shown) await showChromeWindow(page);
            const notifyTyping = () => respond({ progress: 'typing', profile: label });
            result = { ...await enterDraft(page, videoId, draft, 32, label, notifyTyping), profile: label };
            if (result.status === 'login_required') {
              if (context.pages().some(candidate => !managedPages.has(candidate))) {
                result = failure(`${label}의 크롬 창을 닫은 뒤 댓글 달기를 다시 눌러 로그인해 주세요.`);
              } else {
                await context.close();
                if (stopping) break;
                result = await requestLogin(profile, directory, videoId, draft);
              }
            } else {
              pendingLogin = undefined;
              if (result.status === 'entered') {
                const account = await accountImage(page);
                if (account) {
                  pendingPost = { page, videoId, draft, account };
                  result.publish_ready = true;
                } else {
                  result = failure('초안을 입력했지만 게시할 계정을 확인할 수 없습니다. 열린 크롬 창을 확인해 주세요.');
                }
              }
            }
          }
        }
      }
    } catch (error) {
      result = error.code === 'MODULE_NOT_FOUND'
        ? failure('크롬 입력 테스트에 필요한 Playwright를 찾지 못했습니다.')
        : failure('전용 크롬 창을 열지 못했습니다. 선택한 프로필 창이 이미 열려 있다면 닫고 다시 시도해 주세요.');
      if (error.code === 'CHROME_NOT_FOUND') result = failure(error.message);
    }
    if (stopping) break;
    if (['error', 'rejected', 'unknown'].includes(result.status)) {
      if (label) result.profile = label;
      const capture = await captureFailure(failedPage, videoId);
      if (capture) result.capture = capture;
    }
    respond(result);
  }
  await closeBrowsers();
}

if (require.main === module) run().catch(() => { process.exitCode = 1; });

module.exports = { captureFailure, chooseProfile, enterDraft, publishDraft, showChromeWindow };
