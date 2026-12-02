const assert = require('node:assert/strict');
const { chromium } = require('playwright');
const { captureFailure, enterDraft, chooseProfile, publishDraft } = require('../outputs/track-2-agent/chrome_comment_input.cjs');

(async () => {
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const errors = [];
  try {
    const page = await browser.newPage({ viewport: { width: 1320, height: 700 } });
    await page.addInitScript(() => {
      const desktop = new EventTarget();
      desktop.sent = [];
      desktop.postMessage = message => desktop.sent.push(message);
      Object.defineProperty(window.chrome, 'webview', {value:desktop});
    });
    page.on('pageerror', error => errors.push(error.message));
    page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
    await page.route('https://www.youtube-nocookie.com/**', route => route.fulfill({ contentType:'text/html', body:'<title>Player fixture</title>' }));
    await page.route('https://i.ytimg.com/**', route => route.fulfill({path:'outputs/track-2-prototype/wireframe-thumbnail.png'}));
    const requests = [];
    const chromeRequests = [];
    const publishRequests = [];
    const published = [];
    let finishTyping, finishPublish, publishReady;
    const publishing = new Promise(resolve => { publishReady = resolve; });
    await page.route('**/api/comment-progress/*', route => route.fulfill({json:finishTyping
      ? {progress:'typing', profile:'유튜브1'} : {}}));
    await page.route('**/api/comment-input', async route => {
      const {progress_id, ...input} = route.request().postDataJSON();
      assert.match(progress_id, /^[0-9a-f-]{36}$/);
      chromeRequests.push(input);
      if (chromeRequests.length === 3) await new Promise(resolve => { finishTyping = resolve; });
      return route.fulfill({json:chromeRequests.length === 1
        ? {status:'login_opened', profile:'유튜브1', message:'유튜브1 로그인 창을 열었습니다.'}
        : {status:'entered', profile:'유튜브1', ...(chromeRequests.length > 2 ? {ticket:'test-ticket'} : {})}});
    });
    await page.route('**/api/publications', route => route.fulfill({json:{items:published, count:published.length}}));
    await page.route('**/api/comment-publish', async route => {
      const request = route.request().postDataJSON();
      assert.deepEqual(request, {ticket:'test-ticket'});
      publishRequests.push(request);
      const {video_id, draft} = chromeRequests.at(-1);
      const url = `https://www.youtube.com/watch?v=${video_id}&lc=fixture-comment`;
      await new Promise(resolve => {
        finishPublish = resolve;
        publishReady();
      });
      published.push({video_id, draft, url, profile:'유튜브1', title:'요즘 커플 궁합 이야기',
        status:'published', created:'2026-12-02T06:18:24Z'});
      return route.fulfill({json:{status:'published', url}});
    });
    await page.route('**/api/video', route => {
      const {url} = route.request().postDataJSON();
      if (!url.startsWith('https://youtu.be/')) {
        return route.fulfill({status:400,json:{error:'유튜브 동영상, Shorts 또는 공유 링크를 입력해 주세요.'}});
      }
      return route.fulfill({json:{video:{
        video_id:'direct00001', title:'링크로 불러온 커플 상담', channel:'관계 이야기',
        published:'2025.11.28', caption_language:'',excerpt_start:0,needs_transcript:true,embeddable:false,
      }}});
    });
    const searches = [];
    const initialVideoId = 'start000001';
    const availableVideos = [
      {video_id:initialVideoId, title:'앱 첫 실행에서 추천한 연애 영상', needs_transcript:false},
      {video_id:'start000002', title:'처음에 추천한 두 번째 연애 영상'},
      {video_id:'start000003', title:'처음에 추천한 세 번째 연애 영상'},
      {video_id:'newvid00001', title:'요즘 커플 궁합 이야기'},
      {video_id:'newvid00003', title:'다시 추천한 두 번째 연애 영상'},
      {video_id:'newvid00004', title:'다시 추천한 세 번째 연애 영상'},
      {video_id:'newvid00002', title:'최근 연애 고민 상담'},
    ];
    await page.route('**/api/recommend', route => {
      const payload = route.request().postDataJSON();
      searches.push(payload);
      const videos = availableVideos.filter(item => !payload.seen.includes(item.video_id))
        .map(video => ({channel:'관계 이야기',published:'2026.11.28',
          caption_language:'',excerpt_start:0,needs_transcript:true,...video}));
      return route.fulfill({json:payload.limit ? {videos:videos.slice(0, payload.limit)} : {video:videos[0]}});
    });
    const drafts = [
      '7년을 함께했는데 결혼을 바라보는 마음은 다를 수 있다는 얘기가 남네요. 붉은실 운명원에서는 이런 관계의 궁합을 어떻게 풀어볼까요?',
      '지금도 행복한데 결혼해야 하냐는 말에 두 사람이 보는 미래가 다르게 느껴졌어요. 붉은실 운명원의 궁합 풀이에서는 그런 차이를 어떻게 볼까요?',
      '오래 만났기에 계속 기다려야 할지 어렵겠어요. 좋아하는 마음과 결혼에 대한 마음이 다른 관계를 붉은실 운명원에서는 어떻게 해석할까요?',
    ].map(draft => `01:03 ${draft}`);
    await page.route('**/api/drafts', route => {
      const request = route.request();
      assert.equal(request.method(), 'POST');
      const payload = request.postDataJSON();
      requests.push(payload);
      if (['newvid00001','direct00001'].includes(payload.video_id)) {
        if (payload.video_id === 'direct00001' && !payload.refresh && !payload.transcript) {
          return route.fulfill({json:{status:'needs_review',reason:'댓글에 넣을 재생 시간을 확인하지 못했습니다.',drafts:[]}});
        }
        const quote = '궁합은 어떤가요?';
        const draft = payload.tone === 'casual'
          ? '결혼 얘기하다 갑자기 궁합 묻는 거 너무 현실 같네요 ㅋㅋ 붉은실 운명원에서는 어떻게 풀어볼지 궁금해요.'
          : '결혼 시기를 이야기하다 서로의 궁합을 묻는 장면이 인상적이네요. 붉은실 운명원에서는 이런 궁합을 어떻게 풀어볼까요?';
        return route.fulfill({json:{
          status:'ready', issue:'두 사람의 궁합과 결혼 시기가 궁금하다.',
          evidence:{
            source:payload.transcript ? 'caption' : 'video_speech', quote, start_seconds:1369, timestamp:'22:49',
          },
          drafts:[`22:49 ${draft}`],
        }});
      }
      return route.fulfill({json:{
        status:'ready', issue:'오래 만난 연인과 결혼에 대한 생각이 다르다.',
        evidence:{source:'caption', start_seconds:63, timestamp:'01:03', quote:'Should I keep waiting?', quote_ko:'계속 기다려야 할까요?'},
        drafts: requests.length === 1 ? drafts : drafts.slice().reverse(),
      }});
    });
    const response = await page.goto('http://127.0.0.1:4187/index.html');
    assert.equal(response.status(), 200, 'prototype page must be served');
    const firstVideo = page.getByRole('radio', { name: /앱 첫 실행에서 추천한 연애 영상/ });
    await firstVideo.waitFor({timeout:5000});
    const videoList = page.getByRole('radiogroup', {name:'댓글을 달 영상'});
    assert.equal(await videoList.getByRole('radio').count(), 3);
    assert.deepEqual(searches, [{seen:[],limit:3}], 'opening the app requests a batch of unseen recommendations');
    const desktopMessage = data => page.evaluate(message => {
      window.chrome.webview.dispatchEvent(new MessageEvent('message', {data:message}));
    }, data);
    await desktopMessage({type:'app-version',version:'0.1.5'});
    const updateButton = page.getByRole('button', {name:'버전 업데이트',exact:true});
    assert.equal(await page.locator('#app-version').innerText(), 'v0.1.5');
    await updateButton.click();
    assert.deepEqual(await page.evaluate(() => window.chrome.webview.sent), ['check-version-update']);
    assert.equal(await updateButton.isEnabled(), false);
    await desktopMessage({type:'update-status',busy:false,message:'설치할 새 버전이 없습니다.'});
    assert.equal(await page.locator('#update-status').innerText(), '설치할 새 버전이 없습니다.');
    assert.equal(await updateButton.isEnabled(), true);
    await desktopMessage({type:'update-status',busy:false,message:''});

    assert.equal(await page.locator('.workspace > section:visible').count(), 1, 'recommendations fill the workspace before review');
    const [workspace, chooser] = await Promise.all(['.workspace', '#screen-1'].map(selector => page.locator(selector).boundingBox()));
    assert.equal(chooser.width, workspace.width);
    const cards = await Promise.all((await videoList.locator('.video-choice').all()).map(card => card.boundingBox()));
    assert.equal(new Set(cards.map(card => card.y)).size, 1, 'desktop recommendations appear side by side');
    const button = text => page.getByRole('button', { name: text, exact: true });
    const tone = page.getByRole('combobox', { name:'말투', exact:true });

    assert.equal(await button('댓글 달기').isVisible(), false);
    assert.equal(await page.getByRole('table').isVisible(), false, 'empty history only shows the empty message');
    assert.equal(await page.locator('.phases').isVisible(), false, 'posting steps take space only while posting');
    await page.setViewportSize({ width: 1320, height: 900 });
    const tallLayout = await page.evaluate(() => ({
      bottomGap: innerHeight - document.querySelector('main').getBoundingClientRect().bottom,
      historyGap: document.querySelector('.history-panel').getBoundingClientRect().top -
        document.querySelector('.workspace').getBoundingClientRect().bottom,
    }));
    assert.ok(tallLayout.bottomGap >= 0 && tallLayout.bottomGap <= 16, 'outer panel reaches the bottom gutter');
    assert.ok(tallLayout.historyGap >= 8 && tallLayout.historyGap <= 24, 'history stays close to the workspace');
    await page.setViewportSize({ width: 1320, height: 700 });
    const firstThumb = page.locator('#recommended-video .thumb').first();
    const shortThumb = await firstThumb.boundingBox();
    await page.setViewportSize({ width: 375, height: 800 });
    const narrowCards = await Promise.all((await videoList.locator('.video-choice').all()).map(card => card.boundingBox()));
    assert.equal(new Set(narrowCards.map(card => card.x)).size, 1, 'narrow windows stack the video cards');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    await page.setViewportSize({ width: 1320, height: 700 });
    await page.getByRole('radio', {name:/처음에 추천한 두 번째/}).check();
    await firstThumb.click();
    assert.equal(await firstVideo.isChecked(), true, 'clicking the thumbnail selects its video');
    assert.equal(requests.length, 0, 'choosing a different video does not start generation');
    assert.equal(await page.locator('#screen-2').isVisible(), false, 'the chooser keeps its size until entering review');
    await button('초안 검토로').click();
    await page.getByText('초안 준비됨').waitFor();
    assert.equal(await page.locator('.workspace > section:visible').count(), 3);
    const [first, review, post] = await Promise.all([1, 2, 3].map(index => page.locator(`#screen-${index}`).boundingBox()));
    assert.equal(post.x, first.x);
    assert.ok(post.y >= first.y + first.height);
    assert.ok(review.x > first.x);
    const history = page.locator('.history-panel');
    await page.waitForFunction(() => document.querySelector('.history-panel').getBoundingClientRect().x ===
      document.querySelector('.review-grid').getBoundingClientRect().x);
    const reviewContent = await page.locator('.review-grid').boundingBox();
    const desktopHistory = await history.boundingBox();
    assert.equal(desktopHistory.x, reviewContent.x, 'desktop history uses the right column');
    assert.equal(desktopHistory.width, reviewContent.width);
    const desktopHistoryGap = desktopHistory.y - (reviewContent.y + reviewContent.height);
    assert.ok(desktopHistoryGap >= 8 && desktopHistoryGap <= 24, 'history starts just below the review');
    assert.equal(await tone.inputValue({timeout:2000}), 'plain');
    assert.deepEqual(await tone.locator('option').allTextContents(), ['담백한 해요체', '편한 댓글체']);
    assert.ok((await firstThumb.boundingBox()).height < shortThumb.height, 'short desktop windows compact the list after entering review');
    assert.equal(await page.locator('#watch-original').getAttribute('href'), `https://www.youtube.com/watch?v=${initialVideoId}&t=63s`);
    assert.equal(await page.locator('#evidence').textContent(), '계속 기다려야 할까요?');
    assert.equal(await page.locator('#evidence-original').isVisible(), false);
    await page.getByText('원문 보기', {exact:true}).click();
    assert.equal(await page.locator('#evidence-original').innerText(), 'Should I keep waiting?');
    await page.setViewportSize({ width: 1600, height: 900 });
    const wide = await Promise.all(['main', '#screen-1', '#screen-2'].map(selector => page.locator(selector).boundingBox()));
    await page.setViewportSize({ width: 1920, height: 900 });
    const wider = await Promise.all(['main', '#screen-1', '#screen-2'].map(selector => page.locator(selector).boundingBox()));
    assert.ok(wider.every((box, index) => box.width > wide[index].width), 'all columns grow on a wider window');
    const sidebarShare = ([, left, right]) => left.width / (left.width + right.width);
    assert.ok(Math.abs(sidebarShare(wide) - sidebarShare(wider)) < 0.02, 'desktop proportions are stable');

    await page.locator('main').evaluate(el => { el.style.inlineSize = '650px'; });
    assert.equal(await page.locator('.workspace').evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length), 1);
    await page.locator('main').evaluate(el => { el.style.inlineSize = ''; });
    await page.setViewportSize({ width: 520, height: 800 });
    assert.ok((await page.locator('#review-thumb').boundingBox()).height < 100, 'small screens use a compact preview before play');
    await page.setViewportSize({ width: 1320, height: 700 });
    assert.equal(await firstVideo.isChecked(), true, 'resizing preserves the selected video');
    assert.equal(requests.length, 1, 'resizing does not regenerate drafts');
    await button('근거 자막 · 01:03부터 재생').click();
    assert.ok((await page.locator('#review-media iframe').getAttribute('src')).includes(`embed/${initialVideoId}?start=63&`));
    assert.equal(await page.getByRole('checkbox').count(), 0);
    assert.equal(await button('댓글 달기').isEnabled(), true);
    assert.equal(await page.getByText('아직 게시한 댓글이 없습니다.').isVisible(), true);
    const candidates = page.getByRole('group', { name: '댓글 초안' });
    const recommendedDraft = candidates.getByRole('radio', { name: /추천 초안/ });
    assert.equal(await recommendedDraft.isChecked(), true);
    assert.equal(await firstVideo.isChecked(), true);
    const originalDraft = await page.locator('#draft').textContent();
    await button('초안 다시 생성').click();
    await page.getByText('초안 준비됨').waitFor();
    assert.notEqual(await page.locator('#draft').textContent(), originalDraft);
    assert.deepEqual(requests, [{video_id:initialVideoId, refresh:false, tone:'plain'}, {video_id:initialVideoId, refresh:true, tone:'plain'}]);
    assert.equal(await recommendedDraft.isChecked(), true);
    assert.equal(await button('댓글 달기').isEnabled(), true);
    await page.getByText('다른 초안 2개', { exact: true }).click();
    assert.equal(await candidates.getByRole('radio').count(), 3);
    const alternative = candidates.getByRole('radio', { name: /대안 2/ });
    await alternative.check();
    const expected = await page.locator('#post-draft').innerText();
    const chosen = await page.locator('#draft-options label').last().locator('.alternative-text').innerText();
    assert.equal(expected, chosen);
    assert.match(expected, /^01:03 /);
    const timestampLink = page.locator('#post-draft').getByRole('link', { name:'01:03 영상 구간 열기' });
    assert.equal(await timestampLink.getAttribute('href', { timeout:2000 }), `https://www.youtube.com/watch?v=${initialVideoId}&t=63s`);
    assert.equal(await page.getByRole('combobox', {name:'크롬 프로필'}).count(), 0);
    await button('댓글 달기').click();
    await page.getByText('유튜브1 로그인 창을 열었습니다.', {exact:true}).waitFor();
    assert.deepEqual(chromeRequests[0], {video_id:initialVideoId, draft:chosen});
    assert.equal(await button('다른 계정 선택').isVisible(), true);
    await button('로그인 후 계속').click();
    await page.getByText('유튜브1 초안 입력 완료. 앱에서 게시할 계정을 확인할 수 없습니다.', {exact:true}).waitFor();
    assert.deepEqual(chromeRequests[1], {...chromeRequests[0], resume:true});
    assert.equal(publishRequests.length, 0);
    assert.equal(await page.locator('#history tr').count(), 0);
    await button('모의 게시').click();
    assert.equal(await page.locator('.phases').isVisible(), true);
    await page.waitForFunction(() => document.querySelector('#post-draft').textContent.length > 0);
    const partial = await page.locator('#post-draft').innerText();
    assert.ok(expected.startsWith(partial) && partial.length < expected.length);
    assert.equal(await page.locator('#history tr').count(), 0);
    await page.getByText('모의 게시 완료', { exact: true }).first().waitFor();
    assert.equal(await page.locator('#post-draft').innerText(), expected);
    assert.equal(await page.locator('#history tr').count(), 1);
    assert.equal(await page.getByRole('table').isVisible(), true);
    assert.equal(await page.locator('#history tr td').nth(3).innerText(), chosen);
    assert.equal(await button('댓글 달기').isEnabled(), false);

    await button('새 영상 추천').click();
    const replacement = page.getByRole('radio', {name:/요즘 커플 궁합 이야기/});
    await replacement.waitFor();
    assert.equal(await videoList.getByRole('radio').count(), 3);
    assert.equal(await firstVideo.count(), 0);
    assert.equal(await page.locator('#screen-2').isVisible(), false, 'new recommendations return to the full-width chooser');
    assert.equal(await replacement.isChecked(), false);
    assert.equal(requests.length, 2, 'changing the recommendation does not request generation');
    assert.equal(await page.locator('#review-media iframe').count(), 0);
    assert.equal(await page.locator('#draft-panel').isVisible(), false);
    assert.equal(await button('댓글 달기').isVisible(), false);
    await replacement.check();
    await button('초안 검토로').click();
    await page.getByText('초안 준비됨').waitFor();
    assert.deepEqual(requests.at(-1), {video_id:'newvid00001',refresh:false,tone:'plain'});
    assert.equal(await page.getByLabel('유튜브 자막', {exact:true}).isVisible(), false);
    await button('영상 발화 자동 분석 · 22:49부터 재생').click();
    assert.match(await page.locator('#review-media iframe').getAttribute('src'), /newvid00001\?start=1369&/);
    assert.equal(await page.locator('#post-draft a').getAttribute('href'),
      'https://www.youtube.com/watch?v=newvid00001&t=1369s');
    assert.equal(await page.locator('#speech-note').isVisible(), true);
    await tone.selectOption('casual');
    await page.locator('#draft').filter({hasText:/22:49.*ㅋㅋ/}).waitFor();
    assert.deepEqual(requests.at(-1), {video_id:'newvid00001',refresh:true,tone:'casual',start_seconds:1369});
    assert.equal(await page.locator('#post-draft a').getAttribute('href'),
      'https://www.youtube.com/watch?v=newvid00001&t=1369s');
    assert.ok((await page.context().cookies('http://127.0.0.1:4188/'))
      .some(cookie => cookie.name === 'track2_draft_tone' && cookie.value === 'casual'));
    const transcript = '22:49\n저희 둘의 만약에 궁합은 어떤가요?';
    await button('자막 직접 입력').click();
    await page.getByLabel('유튜브 자막', {exact:true}).fill(transcript);
    await button('초안 생성').click();
    await page.getByText('초안 준비됨').waitFor();
    assert.deepEqual(requests.at(-1), {video_id:'newvid00001',refresh:false,tone:'casual',transcript});
    assert.equal(await page.locator('#speech-note').isVisible(), false);
    assert.equal(await button('근거 자막 · 22:49부터 재생').isVisible(), true);
    assert.equal(await page.locator('#watch-original').getAttribute('href'), 'https://www.youtube.com/watch?v=newvid00001&t=1369s');
    assert.equal(await button('댓글 달기').isEnabled(), true);
    assert.equal(await page.locator('#history tr').count(), 1);
    await button('댓글 달기').click();
    await page.locator('#post-status').filter({hasText:'댓글 입력 중'}).waitFor();
    assert.equal(await page.locator('.phases [aria-current]').textContent(), '댓글 입력');
    finishTyping();
    await page.locator('#post-status').filter({hasText:'게시 확인 중'}).waitFor();
    await publishing;
    finishPublish();
    const receipt = page.getByRole('link', {name:'댓글 열기', exact:true});
    assert.equal(await receipt.getAttribute('href'), 'https://www.youtube.com/watch?v=newvid00001&lc=fixture-comment');
    assert.equal(await page.getByRole('link', {name:'댓글 보기', exact:true}).getAttribute('href'), await receipt.getAttribute('href'));
    assert.equal(await button('게시 진행').count(), 0);
    assert.equal(await page.getByRole('dialog').count(), 0);
    assert.equal(publishRequests.length, 1);
    assert.equal(await page.locator('#daily-count').innerText(), '오늘 1 / 10건');
    await page.waitForFunction(() => document.querySelector('#post').disabled);
    const publishedRow = page.locator('#history tr[data-publication]').first();
    await publishedRow.getByRole('cell').first().click();
    const historyDetail = page.getByRole('dialog', {name:'게시 이력 상세'});
    await historyDetail.waitFor({timeout:3000});
    assert.ok(await historyDetail.getByText('요즘 커플 궁합 이야기', {exact:true}).isVisible());
    assert.match(await historyDetail.locator('time').textContent(), /2026.*오후 3:18:24/);
    assert.ok(await historyDetail.getByText(chromeRequests.at(-1).draft, {exact:true}).isVisible());
    assert.ok(await historyDetail.getByText('게시 완료', {exact:true}).isVisible());
    assert.equal(await historyDetail.getByRole('link', {name:'유튜브 댓글 열기'}).getAttribute('href'),
      'https://www.youtube.com/watch?v=newvid00001&lc=fixture-comment');
    await page.keyboard.press('Escape');
    await historyDetail.waitFor({state:'hidden'});
    const openHistory = publishedRow.getByRole('button', {name:'요즘 커플 궁합 이야기'});
    assert.equal(await openHistory.evaluate(el => el === document.activeElement), true);
    await page.keyboard.press('Enter');
    await historyDetail.waitFor();
    await historyDetail.getByRole('button', {name:'닫기'}).click();
    await page.reload();
    await page.getByRole('radio', {name:/최근 연애 고민 상담/}).waitFor();
    await receipt.waitFor();
    assert.equal(await page.locator('#draft-tone').inputValue(), 'casual');
    assert.ok(searches.at(-1).seen.includes('newvid00001'), 'seen videos survive refresh');
    await button('새 영상 추천').click();
    await page.getByText(/조건에 맞는 새 영상을 찾지 못했습니다/).waitFor();
    assert.equal(requests.length, 5, 'searching for new videos does not request draft generation');

    await page.setViewportSize({ width: 375, height: 800 });
    await page.getByText('유튜브 링크로 불러오기', {exact:true}).click();
    const videoLink = page.getByRole('textbox',{name:'유튜브 영상 링크'});
    await videoLink.fill('https://example.org/video');
    await button('불러오기').click();
    await page.getByText(/동영상, Shorts 또는 공유 링크/).waitFor();
    assert.equal(await page.getByRole('radio',{name:/최근 연애 고민 상담/}).isVisible(), true);
    await videoLink.fill('https://youtu.be/direct00001');
    await button('불러오기').click();
    await page.getByRole('radio',{name:/링크로 불러온 커플 상담/}).waitFor();
    assert.equal(await page.getByRole('radio',{name:/링크로 불러온 커플 상담/}).isChecked(), true);
    assert.equal(await page.getByRole('radio',{name:/최근 연애 고민 상담/}).isVisible(), true);
    assert.equal(requests.length, 5, 'importing selects the video without generating a draft');
    await button('초안 검토로').click();
    await page.getByText('댓글에 넣을 재생 시간을 확인하지 못했습니다.').waitFor();
    assert.deepEqual(requests.at(-1), {video_id:'direct00001',refresh:false,tone:'casual'});
    assert.equal(await page.getByLabel('유튜브 자막',{exact:true}).isVisible(), true);
    assert.equal(await button('댓글 달기').isEnabled(), false);
    await button('초안 생성 다시 시도').click();
    await page.getByText('초안 준비됨').waitFor();
    assert.deepEqual(requests.at(-1), {video_id:'direct00001',refresh:true,tone:'casual'});
    assert.equal(await page.locator('#watch-original').getAttribute('href'), 'https://www.youtube.com/watch?v=direct00001&t=1369s');
    assert.equal(await button('영상 재생').isVisible(), false);
    assert.equal(await page.locator('#evidence-time').textContent(), '영상 발화 자동 분석 · 22:49');
    assert.equal(await page.locator('#post-draft a').getAttribute('href'),
      'https://www.youtube.com/watch?v=direct00001&t=1369s');
    assert.equal(await page.locator('.workspace').evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length), 1);
    assert.equal(await page.locator('.workspace > section:visible').count(), 3);
    const mobileHistory = await history.boundingBox();
    const mobilePost = await page.locator('#screen-3').boundingBox();
    assert.ok(mobileHistory.y >= mobilePost.y + mobilePost.height, 'narrow windows keep history below posting');
    assert.equal(mobileHistory.width, mobilePost.width);
    assert.equal(await receipt.isVisible(), true, 'publication links survive moving the history panel');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    assert.deepEqual(errors, ['Failed to load resource: the server responded with a status of 400 (Bad Request)']);
    await page.unroute('**/api/drafts');
    await page.route('**/api/drafts', route => route.fulfill({
      status:503, json:{error:'Gemini API 키를 설정해 미리보기 서버를 다시 시작해 주세요.'},
    }));
    await page.reload();
    await page.getByText(/조건에 맞는 새 영상을 찾지 못했습니다/).waitFor();
    assert.equal(await page.locator('#recommended-video').isVisible(), false, 'opening with no unseen results stays empty');
    availableVideos.push({video_id:'retry000001', title:'다시 검색해서 찾은 연애 영상'});
    await button('새 영상 추천').click();
    await page.getByRole('radio', {name:/다시 검색해서 찾은 연애 영상/}).check();
    await button('초안 검토로').click();
    await page.getByText(/Gemini API 키를 설정/).waitFor();
    assert.equal(await button('초안 생성 다시 시도').isVisible(), true);
    assert.equal(await button('댓글 달기').isEnabled(), false);
    assert.equal(await page.locator('#draft-panel').isVisible(), false);
    await page.setViewportSize({width:1320,height:700});
    published.push(...Array.from({length:24}, (_, index) => ({
      id:index + 2, video_id:`history${String(index).padStart(4, '0')}`, title:`이력 테스트 영상 ${index + 1}`,
      profile:'유튜브1', draft:'영상 속 고민에 대한 검토용 댓글입니다.', status:'rejected',
      created:'2026-12-01T06:00:00Z', detail:'게시 결과를 확인할 수 없습니다.', url:'', has_capture:index === 0,
    })));
    await page.route('**/api/publication-capture/2', route => route.fulfill({path:'outputs/track-2-prototype/wireframe-thumbnail.png'}));
    await page.reload();
    const listScroll = page.getByRole('region', {name:'게시 이력 목록'});
    await listScroll.getByRole('row').nth(25).waitFor();
    assert.equal(await listScroll.evaluate(el => el.scrollHeight > el.clientHeight), true);
    assert.equal(await listScroll.evaluate(el => getComputedStyle(el).overscrollBehaviorY), 'contain');
    await page.evaluate(() => { document.body.style.minHeight = '160vh'; });
    await listScroll.hover();
    const dashboardScroll = await page.evaluate(() => window.scrollY);
    await page.mouse.wheel(0, 500);
    await page.waitForFunction(() => document.querySelector('#history-table').scrollTop > 0);
    assert.equal(await page.evaluate(() => window.scrollY), dashboardScroll, 'scrolling history leaves the dashboard in place');
    await listScroll.getByRole('button', {name:'이력 테스트 영상 1', exact:true}).click();
    const failureImage = historyDetail.getByRole('img', {name:'실패가 발생한 크롬 화면'});
    assert.equal(await failureImage.getAttribute('src'), '/api/publication-capture/2');
    assert.ok(await failureImage.evaluate(async img => { await img.decode(); return img.naturalWidth > 0; }));
    await historyDetail.getByRole('button', {name:'닫기'}).click();
    const picker = await browser.newPage();
    const firstChoice = chooseProfile(picker);
    await picker.getByRole('button', {name:/유튜브1/}).click();
    assert.equal(await firstChoice, 'youtube1');
    const canceledChoice = chooseProfile(picker);
    await picker.getByRole('button', {name:/유튜브3/}).waitFor();
    await picker.close();
    assert.equal(await canceledChoice, null);
    const composerContext = await browser.newContext();
    const composer = await composerContext.newPage();
    const testVideoId = '_Y2_l5AIMTE';
    const testVideoUrl = `https://www.youtube.com/watch?v=${testVideoId}`;
    await composer.route('https://www.youtube.com/**', route => route.fulfill({
      contentType:'text/html',
      body:`<ytd-masthead><button id="avatar-btn"><img src="https://yt3.ggpht.com/test-avatar=s88">테스트 계정</button></ytd-masthead>
        <div style="height:1500px">추천 영상</div>
        <ytd-comments style="display:block"><ytd-comments-header-renderer>
          <button id="simplebox-placeholder" onclick="this.hidden=true;document.querySelector('#contenteditable-root').hidden=false">댓글 추가</button>
          <div id="contenteditable-root" contenteditable="plaintext-only" aria-label="댓글 추가..." hidden></div>
          <button id="submit-button" onclick="
            document.body.dataset.published='true';
            const draft=document.querySelector('#contenteditable-root').textContent;
            const thread=document.createElement('ytd-comment-thread-renderer');
            thread.innerHTML='<ytd-comment-view-model><a id=&quot;author-thumbnail&quot;><img src=&quot;https://yt3.ggpht.com/rendered-comment-avatar=s48&quot;></a><a data-receipt>방금</a><span id=&quot;content-text&quot;></span></ytd-comment-view-model>';
            thread.querySelector('#content-text').textContent=draft;
            document.querySelector('ytd-comments').append(thread);
            setTimeout(() => { thread.querySelector('[data-receipt]').href='/watch?v=_Y2_l5AIMTE&amp;lc=fixture-comment'; }, 13000);
          ">게시</button>
        </ytd-comments-header-renderer></ytd-comments>`,
    }));
    await composer.goto(testVideoUrl);
    const masthead = composer.locator('ytd-masthead');
    const signedInHeader = await masthead.innerHTML();
    await masthead.evaluate(node => {node.innerHTML = '<a href="https://accounts.google.com/">로그인</a>';});
    assert.equal((await enterDraft(composer, testVideoId, chosen, 0)).status, 'login_required');
    await masthead.evaluate((node, html) => {node.innerHTML = html;}, signedInHeader);
    const editor = composer.locator('#contenteditable-root');
    let typingStarted = 0;
    assert.deepEqual(await enterDraft(composer, testVideoId, chosen, 0, '유튜브1', () => { typingStarted++; }), {status:'entered'});
    assert.equal(typingStarted, 1);
    assert.equal(await editor.innerText(), chosen);
    assert.deepEqual(await enterDraft(composer, testVideoId, chosen, 0), {status:'entered'});
    assert.match((await enterDraft(composer, testVideoId, `${chosen} 변경`, 0)).error, /작성 중인 내용/);
    assert.ok(Buffer.from(await captureFailure(composer, testVideoId), 'base64').subarray(0, 8).equals(Buffer.from('89504e470d0a1a0a', 'hex')));
    assert.equal(await captureFailure(composer, 'newvid00001'), undefined);
    const commentHeader = composer.locator('ytd-comments-header-renderer');
    await commentHeader.evaluate(header => {
      header.hidden = true;
      const warning = document.createElement('ytd-message-renderer');
      warning.style.display = 'block';
      warning.textContent = '댓글이 사용 중지되었습니다.';
      header.after(warning);
    });
    assert.ok(await captureFailure(composer, testVideoId), 'captures the disabled-comment message without an editor');
    await commentHeader.evaluate(header => { header.nextElementSibling.remove(); header.hidden = false; });
    assert.equal(await editor.innerText(), chosen);
    assert.equal(await composer.locator('body').getAttribute('data-published'), null);
    assert.equal((await publishDraft(composer, testVideoId, chosen, 'https://yt3.ggpht.com/other-avatar')).status, 'rejected');
    assert.equal(composer.isClosed(), false);
    assert.equal(await composer.locator('body').getAttribute('data-published'), null);
    await composer.locator('ytd-comments').evaluate((comments, draft) => {
      const older = document.createElement('ytd-comment-thread-renderer');
      older.innerHTML = '<ytd-comment-view-model><a id="author-thumbnail"><img src="https://yt3.ggpht.com/other-avatar=s48"></a><a href="/watch?v=_Y2_l5AIMTE&lc=older-fixture-comment">지난주</a><span id="content-text"></span></ytd-comment-view-model>';
      older.querySelector('#content-text').textContent = draft;
      comments.append(older);
    }, chosen);
    const otherTab = await composerContext.newPage();
    assert.deepEqual(await publishDraft(composer, testVideoId, chosen, 'https://yt3.ggpht.com/test-avatar'),
      {status:'published', url:'https://www.youtube.com/watch?v=_Y2_l5AIMTE&lc=fixture-comment'});
    assert.equal(composer.isClosed(), true);
    assert.equal(otherTab.isClosed(), false);
    console.log('PASS: draft workflow, isolated Chrome profile and composer, automatic publication, and verified publication history');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
