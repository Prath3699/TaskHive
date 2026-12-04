import sys, json, time
from playwright.sync_api import sync_playwright

EXE = '/root/.cache/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-linux64/chrome-headless-shell'
BASE = 'http://localhost:3000'
ok = True
def check(name, cond):
    global ok
    print(('PASS' if cond else 'FAIL'), name)
    if not cond: ok = False

with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=EXE)
    ctx = b.new_context(viewport={'width': 1280, 'height': 900})
    p = ctx.new_page()
    errs = []
    p.on('pageerror', lambda e: errs.append(str(e)))
    p.on('console', lambda m: errs.append(m.text) if m.type == 'error' else None)

    # 1. unauthenticated visit -> login screen with new layout
    p.goto(BASE + '/')
    p.wait_for_selector('#login-screen', timeout=8000)
    p.wait_for_timeout(1500)
    check('login visible', p.evaluate("document.body.classList.contains('show-login')"))
    check('login form rendered', p.query_selector('#login-form') is not None)
    check('aside panel present', p.query_selector('.login-aside') is not None)
    check('footer present', p.query_selector('.login-footer') is not None)
    check('remember checkbox present', p.query_selector('#login-remember') is not None)
    check('forgot link present', p.query_selector('#forgot-link') is not None)
    aside_w = p.evaluate("document.querySelector('.login-aside').getBoundingClientRect().width")
    check('aside has real width (desktop)', aside_w > 300)
    p.screenshot(path='/tmp/login_desktop.png')

    # 2. wrong password -> error notice stays on login
    p.fill('#login-email', 'parth@catlas.inc')
    p.fill('#login-password', 'wrongpass')
    p.click('#login-submit')
    p.wait_for_selector('.login-notice', timeout=5000)
    check('bad creds shows notice', 'Invalid' in p.inner_text('.login-notice'))
    check('still on login screen', p.evaluate("document.body.classList.contains('show-login')"))

    # 3. remember-me: tick + correct login -> session cookie + email persisted
    p.check('#login-remember')
    p.fill('#login-email', 'parth@catlas.inc')
    p.fill('#login-password', 'password')
    p.click('#login-submit')
    p.wait_for_function("!document.body.classList.contains('show-login')", timeout=8000)
    cookies = ctx.cookies()
    check('session cookie set', any(c['name'] == 'taskhive_session' for c in cookies))
    sess = next(c for c in cookies if c['name'] == 'taskhive_session')
    check('cookie httpOnly', sess['httpOnly'])
    check('cookie sameSite Lax', sess['sameSite'] == 'Lax')
    stored = p.evaluate("localStorage.getItem('th_login_email')")
    check('remember-me stores email only', stored == 'parth@catlas.inc')

    # 4. authorization: data API works with the session; anonymous gets 401
    r = p.request.get(BASE + '/api/bootstrap')
    check('authed bootstrap 200', r.status == 200)
    anon = p.request.fetch(BASE + '/api/tasks', method='GET')
    check('anonymous /api/tasks 401', anon.status == 401)

    # 5. demo workspace is read-only (role enforcement)
    mut = p.request.fetch(BASE + '/api/tasks', method='POST',
                          data=json.dumps({'title': 'x', 'projectId': 'p1'}),
                          headers={'content-type': 'application/json'})
    check('demo ws mutation denied 403', mut.status == 403)

    # 6. logout -> back to login screen, email pre-filled
    p.evaluate('''() => { const b=document.getElementById('logout-btn'); if(b) b.click(); }''')
    p.wait_for_function("document.body.classList.contains('show-login')", timeout=8000)
    val = p.input_value('#login-email')
    check('email pre-filled after logout (remember me)', val == 'parth@catlas.inc')
    p.screenshot(path='/tmp/login_prefill.png')

    # 7. signup page renders with strength meter
    p.evaluate("location.hash = '#/signup'")
    p.wait_for_selector('#signup-form', timeout=5000)
    check('signup card renders', p.query_selector('#signup-password') is not None)
    p.fill('#signup-password', 'abc')
    w1 = p.evaluate("document.getElementById('signup-pw-fill').style.width")
    p.fill('#signup-password', 'Str0ng!Passw0rd')
    w2 = p.evaluate("document.getElementById('signup-pw-fill').style.width")
    check('strength meter grows', w1 != w2 and w2 == '100%')
    p.screenshot(path='/tmp/signup_desktop.png')

    # 8. fresh account creation + role-based admin check
    em = f'verify{int(time.time())}@example.com'
    p.fill('#signup-name', 'Verify Bot')
    p.fill('#signup-email', em)
    p.fill('#signup-password', 'Str0ng!Passw0rd')
    p.click('#signup-submit')
    p.wait_for_function("!document.body.classList.contains('show-login')", timeout=8000)
    me = p.request.get(BASE + '/api/auth/me').json()
    check('new user is admin of own ws', me['workspace']['role'] == 'admin')

    # 9. mobile viewport collapses the aside
    pm = ctx.new_page()
    pm.set_viewport_size({'width': 420, 'height': 800})
    pm.goto(BASE + '/#/login')
    pm.reload()
    pm.wait_for_selector('#login-form', timeout=8000)
    vis = pm.evaluate("getComputedStyle(document.querySelector('.login-aside')).display")
    check('aside hidden on mobile', vis == 'none')
    pm.screenshot(path='/tmp/login_mobile.png')

    check('no page errors', len(errs) == 0)
    if errs: print('ERRORS:', errs[:5])
    b.close()

print('RESULT:', 'ALL PASS' if ok else 'FAILURES')
sys.exit(0 if ok else 1)
