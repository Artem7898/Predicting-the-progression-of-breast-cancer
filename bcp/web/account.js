import {t} from './locale.js'
import {icon} from './graphics.js'

// The session cookie is HttpOnly. Do not mirror credentials or uploads in web storage.
async function accountRequest(action, fields) {
  const options = action === 'session' ? {} : {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-OncoLens': '1'},
    body: JSON.stringify(fields)
  }
  const response = await fetch('/api/' + action, {...options, cache: 'no-store'})
  const state = await response.json()
  if (!response.ok) throw Error(state.error)
  return state
}

function field(name, label, autocomplete, maxLength) {
  const type = name === 'username' ? 'text' : 'password'
  return `<label class="credential">${t(label)}
    <input name="${name}" type="${type}" autocomplete="${autocomplete}"
      required maxlength="${maxLength}" autocapitalize="none" spellcheck="false">
  </label>`
}

function credentials(action, session) {
  const signingIn = action === 'login'
  const creating = action === 'register'
  const ending = action === 'delete'
  const needsPassword = creating || session.account
  const autocomplete = creating ? 'new-password' : 'current-password'
  const token = signingIn && session.tokenRequired
  const style = ending ? 'danger' : 'primary'
  return `<form data-credentials="${action}" method="dialog">
    ${needsPassword && !ending ? field('username','username','username',64) : ''}
    ${needsPassword ? field('password','password',autocomplete,256) : ''}
    ${creating ? field('repeat','repeatPassword','new-password',256) : ''}
    ${token ? field('token','sessionToken','off',1024) : ''}
    <div class="feedback" role="alert"></div>
    <button class="btn ${style}" type="submit">${icon(ending?'trash':'lock')}${t(action)}</button>
  </form>`
}

export function accountControls({button, show, notify, processAction, wipe, refresh}) {
  let session, expiryTimer, generation = 0
  const channel = 'BroadcastChannel' in window ? new BroadcastChannel('oncolens-session') : null

  function remember(next) {
    session = next
    clearTimeout(expiryTimer)
    if (session.expiresIn != null && session.authenticated) {
      expiryTimer = setTimeout(reset, Math.max(1, session.expiresIn) * 1000)
    }
  }

  async function sync() {
    const id = ++generation
    try {
      const next = await accountRequest('session')
      if (id !== generation) return
      const changed = !session || ['account','tokenRequired','authenticated','username','canImport']
        .some(key=>session[key] !== next[key])
      remember(next)
      if (changed) await refresh()
    } catch {
      if (id !== generation) return
      remember({authenticated:false, offline:true})
      await refresh()
    }
  }

  function reset() {
    clearTimeout(expiryTimer)
    session = null
    wipe()
    return sync()
  }

  async function submit(action, form) {
    const fields = {}
    if (form) {
      const values = new FormData(form)
      const password = values.get('password') || ''
      if (action === 'register' && password !== values.get('repeat')) throw Error('mismatch')
      if (action === 'register' && [...password].length < 12) throw Error('credentials_format')
      if (action !== 'delete') {
        fields.username = (values.get('username') || '').trim()
        fields.token = values.get('token') || ''
      }
      fields.password = password
      form.querySelectorAll('input[type=password]').forEach(field=>field.value='')
    }
    let next
    try {
      next = await accountRequest(action, fields)
    } catch (error) {
      if (error.message === 'unauthorized' || error.message === 'account_exists') await reset()
      throw error
    }
    // All local tabs must drop the previous workspace on account changes.
    ++generation
    remember(next)
    channel?.postMessage('reset')
    try {
      await refresh()
    } catch (error) {
      if (error.name === 'AbortError') return
      await reset()
      throw error
    }
    notify(t('done_' + action))
  }

  function settings() {
    const label = session.account ? 'signedIn' : session.tokenRequired ? 'tokenAccess' : 'guest'
    const protectedSession = session.account || session.tokenRequired
    show(t('account'),`
      <div class="identity">${icon('person',22)}
        <div><strong id="account-name"></strong><small>${t(protectedSession?'sessionLength':'local')}</small></div>
        ${protectedSession ? button('logout','logout',null,'secondary small') : ''}
      </div>
      ${!session.account ? `<p>${t('accountHint')}</p>${button('registerForm','register','lock','primary')}` : ''}
      <div class="privacy-block">
        <h3>${t('workspace')}</h3><p>${t('clearHint')}</p>
        ${button('clearForm','clearData','trash')}
      </div>
      ${session.account ? `<div class="privacy-block">
        ${button('deleteForm','delete',null,'text-danger')}
      </div>` : ''}
      <div class="feedback" role="alert"></div>`)
    document.querySelector('#account-name').textContent = session.username || t(label)
  }

  function loginPage() {
    if (!session) return ''
    return `<section class="gate"><div class="panel block">
      <div class="gate-icon">${icon('lock',24)}</div>
      <h1>${t('privateArea')}</h1>
      ${session.offline
        ? `<p>${t('unavailable')}</p>${button('retry','retry',null,'primary')}`
        : `<p>${t(session.account?'loginHint':'tokenHint')}</p>${credentials('login', session)}`}
    </div></section>`
  }

  document.addEventListener('submit', e=>{
    const form = e.target
    if (!form.dataset.credentials) return
    e.preventDefault()
    processAction(()=>submit(form.dataset.credentials, form))
  })
  window.addEventListener('focus', ()=>{if (session) sync()})
  window.addEventListener('pageshow', event=>{if(event.persisted) reset()})
  window.addEventListener('pagehide', ()=>{
    ++generation
    clearTimeout(expiryTimer)
    session = null
    wipe()
  })
  if (channel) channel.onmessage = event=>{if(event.data==='reset') reset()}

  return {
    sync, reset, loginPage,
    locked: ()=>!session?.authenticated,
    canImport: ()=>Boolean(session?.canImport),
    actions: {
      retry: reset,
      account: settings,
      registerForm: ()=>show(t('register'),`<p>${t('guestOnly')}</p><p>${t('credentialHint')}</p>${credentials('register',session)}`),
      deleteForm: ()=>show(t('delete'),`<p class="warn">${t('deleteHint')}</p>${credentials('delete',session)}`),
      clearForm: ()=>show(t('clearData'),`<p>${t('clearHint')}</p><div class="feedback" role="alert"></div>
        <div class="actions">${button('wipe','clearData','trash','danger')}${button('close','cancel')}</div>`),
      wipe: ()=>processAction(()=>submit('clear')),
      logout: ()=>processAction(()=>submit('logout'))
    }
  }
}
