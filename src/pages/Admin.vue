<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'
import AiAuthorship from '../components/AiAuthorship.vue'
import { AI_AUTHORSHIP_LABELS, aiAuthorshipFields, aiAuthorshipLabel, usesAiWriting } from '../utils/aiAuthorship.js'
import DailyAiManager from '../components/admin/DailyAiManager.vue'
import MarkdownEditor from '../components/admin/MarkdownEditor.vue'
import GalleryManager from '../components/admin/GalleryManager.vue'
import MediaManager from '../components/admin/MediaManager.vue'
import ProjectManager from '../components/admin/ProjectManager.vue'
import ShelfManager from '../components/admin/ShelfManager.vue'
import CdManager from '../components/admin/CdManager.vue'
import StackManager from '../components/admin/StackManager.vue'
import { localAdmin, deleteFile, getFile, getSession, listDir, logout, putFile, encodeBase64 } from '../utils/adminApi.js'
import { parseFrontmatter } from '../utils/posts.js'

const POSTS_DIR = 'src/posts'
// Drafts are ordinary markdown files that simply live somewhere nothing globs.
// `utils/posts.js` only imports `../posts/*.md`, so a draft is never bundled,
// pre-rendered or listed — a `draft: true` flag inside src/posts would still
// ship the whole text to every visitor in the client bundle.
const DRAFTS_DIR = 'src/drafts'
const NOW_PATH = 'src/content/now.json'

const session = ref(null)
const booting = ref(true)
const view = ref('list')
const tab = ref('posts')
const posts = ref([])
const drafts = ref([])
const nowEvents = ref([])
const nowSha = ref(null)
const loadingPosts = ref(false)
const loadingNow = ref(false)
const error = ref('')
const notice = ref('')
const saving = ref(false)
const mediaOpen = ref(false)
const editor = ref(null)
const stackDirty = ref(false)
const stackBusy = ref(false)
const projectDirty = ref(false)
const shelfDirty = ref(false)
const cdsBusy = ref(false)
const galleryDirty = ref(false)
const galleryBusy = ref(false)

const form = ref(null)
const pristine = ref('')

/* ---------- local recovery ---------- */

// Unsaved work only exists in
// this tab. A crash, a stray back gesture or a mis-clicked "leave anyway" used
// to take it with them. The editor buffer is mirrored into localStorage on a
// debounce and offered back on the next visit.
const RECOVERY_PREFIX = 'leodeng:admin:recovery:'
const RECOVERY_MAX_AGE = 30 * 24 * 60 * 60 * 1000

const recoveries = ref([])
// Captured when the form opens, so renaming the post mid-edit doesn't strand
// the entry under its old key.
const activeRecoveryKey = ref(null)

function readRecoveries() {
  const found = []
  try {
    for (let i = 0; i < localStorage.length; i += 1) {
      const key = localStorage.key(i)
      if (!key?.startsWith(RECOVERY_PREFIX)) continue
      const entry = JSON.parse(localStorage.getItem(key) || 'null')
      if (!entry?.form) continue
      if (Date.now() - entry.savedAt > RECOVERY_MAX_AGE) {
        localStorage.removeItem(key)
        continue
      }
      found.push({ key, ...entry })
    }
  } catch {
    // Storage can be unavailable (private mode, quota, corrupt JSON).
    // Recovery is a safety net, never a hard dependency.
    return []
  }
  return found.sort((a, b) => b.savedAt - a.savedAt)
}

function writeRecovery() {
  if (!activeRecoveryKey.value || !form.value) return
  try {
    localStorage.setItem(
      activeRecoveryKey.value,
      // `pristine` rides along so a restored buffer still knows what the repo
      // held, and the unsaved badge stays accurate.
      JSON.stringify({ savedAt: Date.now(), form: form.value, pristine: pristine.value }),
    )
  } catch { /* out of quota — nothing useful to do here */ }
}

function dropRecovery(key) {
  if (!key) return
  try {
    localStorage.removeItem(key)
  } catch { /* ignore */ }
  recoveries.value = recoveries.value.filter((r) => r.key !== key)
}

let persistTimer = null

// Sources are evaluated during setup, so this watches `form` alone and reads
// `isDirty` inside the callback — the computed is declared further down, and
// naming it here would touch it before initialisation. Every `pristine` update
// is paired with a mutation of `form`, so nothing is missed.
watch(
  form,
  () => {
    clearTimeout(persistTimer)
    if (!form.value) return
    // A clean buffer matches the repo, so any stored copy is now just stale.
    if (!isDirty.value) {
      dropRecovery(activeRecoveryKey.value)
      return
    }
    persistTimer = setTimeout(writeRecovery, 500)
  },
  { deep: true },
)

function restoreRecovery(entry) {
  form.value = { ...entry.form }
  // Recoveries created before the Now editor existed are all post buffers.
  form.value.kind ||= 'post'
  if (form.value.kind === 'post') {
    form.value.aiAuthorship ||= ''
    form.value.aiReason ||= ''
  }
  // Recoveries from the old departure-board editor may still be sitting in
  // localStorage. Keep the writing and translate its presentation fields.
  if (form.value.kind === 'now' && !form.value.status) {
    const oldRemark = String(form.value.remark || '').toLowerCase()
    form.value.status = oldRemark === 'landed'
      ? 'finished'
      : oldRemark === 'delayed'
        ? 'paused'
        : ['weather', 'cruising'].includes(oldRemark)
          ? 'recurring'
          : 'active'
    form.value.finishedAt = form.value.status === 'finished' ? form.value.startedAt : ''
    form.value.updatedAt = ''
  }
  if (form.value.kind === 'now') {
    if (typeof form.value.title !== 'object') {
      form.value.title = { en: form.value.title || '', zh: '' }
    }
    if (typeof form.value.details !== 'object') {
      form.value.details = { en: form.value.details || '', zh: '' }
    }
  }
  tab.value = form.value.kind === 'now' ? 'now' : (form.value.dir === DRAFTS_DIR ? 'drafts' : 'posts')
  pristine.value = entry.pristine ?? ''
  activeRecoveryKey.value = entry.key
  recoveries.value = recoveries.value.filter((r) => r.key !== entry.key)
  view.value = 'edit'
  notice.value = ''
}

function savedAgo(ts) {
  const mins = Math.round((Date.now() - ts) / 60000)
  if (mins < 1) return 'moments ago'
  if (mins < 60) return `${mins} minute${mins === 1 ? '' : 's'} ago`
  const hours = Math.round(mins / 60)
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  const days = Math.round(hours / 24)
  return `${days} day${days === 1 ? '' : 's'} ago`
}

/* ---------- frontmatter <-> form ---------- */

const pad = (n) => String(n).padStart(2, '0')

/** Local wall-clock time, to the minute, in the format `<input datetime-local>` wants. */
function nowLocal() {
  const d = new Date()
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/**
 * `2026-08-05T23:57` -> `2026-08-05T23:57:00+08:00`.
 * The offset is stamped from the browser, and the site renders the date
 * straight out of the string, so a post keeps the time it was written at.
 */
function toIsoWithOffset(local) {
  const minutes = -new Date(local).getTimezoneOffset()
  const sign = minutes >= 0 ? '+' : '-'
  const abs = Math.abs(minutes)
  return `${local}:00${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`
}

/** Any ISO string -> the `YYYY-MM-DDTHH:mm` the picker needs, offset untouched. */
function toLocalInput(iso) {
  if (!iso) return nowLocal()
  const match = String(iso).match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/)
  return match ? `${match[1]}T${match[2]}` : nowLocal()
}

function yaml(value) {
  return `"${String(value ?? '').replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`
}

// Always writes single-line quoted strings. Editors that soft-wrap long values
// into YAML folded scalars are what broke descriptions on the blog index.
function buildMarkdown(d) {
  return [
    '---',
    `title: ${yaml(d.title.trim())}`,
    `date: ${toIsoWithOffset(d.date)}`,
    `description: ${yaml(d.description.trim())}`,
    ...aiAuthorshipFields(d.aiAuthorship, d.aiReason),
    '---',
    '',
    `${d.body.trim()}`,
    '',
  ].join('\n')
}

const AUTO_SLUG_LIMIT = 80

function slugify(text) {
  return String(text)
    .toLowerCase()
    .replace(/['']/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
}

const slugTruncated = computed(() => {
  if (!form.value || form.value.kind !== 'post') return false
  const fullSlug = slugify(form.value.title)
  return fullSlug.length > AUTO_SLUG_LIMIT && form.value.slug === fullSlug.slice(0, AUTO_SLUG_LIMIT)
})

/* ---------- session ---------- */

onMounted(async () => {
  try {
    session.value = await getSession()
    if (session.value) {
      await Promise.all([loadPosts(), loadNow()])
      recoveries.value = readRecoveries()
    }
  } catch (err) {
    error.value = err.message
  } finally {
    booting.value = false
  }
  window.addEventListener('beforeunload', warnIfDirty)

  // A two-finger sideways slide on a macOS trackpad becomes a browser back
  // navigation, which inside an SPA is a silent route change — no beforeunload,
  // no prompt, and a half-written post gone. Containing horizontal overscroll
  // stops the gesture from turning into navigation at all. Scoped to /admin, so
  // swipe-back keeps working everywhere else on the site.
  document.documentElement.style.overscrollBehaviorX = 'contain'
})

onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', warnIfDirty)
  document.documentElement.style.overscrollBehaviorX = ''
})

// Covers leaving the page entirely: reload, tab close, navigating off-site.
function warnIfDirty(event) {
  if (!isDirty.value) return
  event.preventDefault()
  event.returnValue = ''
}

// Covers navigation that stays inside the SPA — the back gesture, the browser's
// back button, any in-app link. beforeunload never fires for these.
onBeforeRouteLeave(() => {
  if (galleryBusy.value || stackBusy.value || cdsBusy.value) return false
  if (!isDirty.value) return true
  return confirm(stackDirty.value ? 'Discard unsaved stack changes and leave the editor?' : 'You have unsaved changes. Leave the editor? They stay on this device and are offered back when you return.')
})

function signIn() {
  window.location.href = '/api/auth'
}

async function signOut() {
  if (stackBusy.value || cdsBusy.value) return
  if (isDirty.value && !confirm('You have unsaved changes. Sign out anyway?')) return
  await logout()
  session.value = null
  posts.value = []
  drafts.value = []
  nowEvents.value = []
  nowSha.value = null
  form.value = null
  view.value = 'list'
}

function handleAuthError(err) {
  if (err.status === 401) {
    session.value = null
    error.value = 'Your session expired. Sign in again.'
  } else {
    error.value = err.message
  }
}

/* ---------- posts ---------- */

async function loadDir(dir) {
  const entries = await listDir(dir)
  const markdown = entries.filter((e) => e.type === 'file' && e.name.endsWith('.md'))

  const loaded = await Promise.all(
    markdown.map(async (entry) => {
      const file = entry.text !== undefined ? {text:entry.text,sha:entry.sha} : await getFile(`${dir}/${entry.name}`)
      const { meta, content } = parseFrontmatter(file?.text || '')
      return {
        dir,
        slug: entry.name.replace(/\.md$/, ''),
        sha: file?.sha || entry.sha,
        title: meta.title || entry.name,
        date: meta.date || '',
        description: meta.description || '',
        aiAuthorship: meta.aiAuthorship || '',
        aiReason: meta.aiReason || '',
        body: content,
      }
    }),
  )

  return loaded.sort((a, b) => new Date(b.date) - new Date(a.date))
}

async function loadPosts() {
  loadingPosts.value = true
  error.value = ''
  try {
    // listDir answers empty for a directory that doesn't exist, so src/drafts
    // needs no bootstrapping — the first saved draft creates it.
    const [published, unpublished] = await Promise.all([loadDir(POSTS_DIR), loadDir(DRAFTS_DIR)])
    posts.value = published
    drafts.value = unpublished
  } catch (err) {
    handleAuthError(err)
  } finally {
    loadingPosts.value = false
  }
}

async function loadNow() {
  loadingNow.value = true
  error.value = ''
  try {
    const file = await getFile(NOW_PATH)
    if (!file) throw new Error(`${NOW_PATH} does not exist.`)

    const data = JSON.parse(file.text)
    if (!Array.isArray(data.events)) throw new Error(`${NOW_PATH} has no events array.`)

    nowEvents.value = data.events
    nowSha.value = file.sha
  } catch (err) {
    if (err instanceof SyntaxError) {
      error.value = `${NOW_PATH} contains invalid JSON.`
    } else {
      handleAuthError(err)
    }
  } finally {
    loadingNow.value = false
  }
}

const items = computed(() => (tab.value === 'drafts' ? drafts.value : posts.value))

function snapshot(d) {
  if (d.kind === 'now') {
    return JSON.stringify([
      d.id, d.title, d.status, d.startedAt, d.finishedAt, d.details,
    ])
  }
  return JSON.stringify([d.slug, d.title, d.description, d.date, d.body, d.aiAuthorship || '', d.aiReason || ''])
}

const isDirty = computed(() => stackDirty.value || stackBusy.value || projectDirty.value || shelfDirty.value || cdsBusy.value || galleryDirty.value || (!!form.value && snapshot(form.value) !== pristine.value))

function selectTab(nextTab) {
  if (nextTab === tab.value || galleryBusy.value || stackBusy.value || cdsBusy.value) return
  if (galleryDirty.value && !confirm('Leave unsaved gallery changes? Metadata can be restored from the Gallery tab.')) return
  if (projectDirty.value && !confirm('Discard unsaved project changes?')) return
  if (shelfDirty.value && !confirm('Leave unsaved shelf changes? They stay on this device and can be restored from the Shelf tab.')) return
  if (stackDirty.value && !confirm('Discard unsaved stack changes?')) return
  tab.value = nextTab
}

function newPost() {
  form.value = {
    kind: 'post',
    // `dir: null` means nothing has been written yet — the button you press
    // decides whether it lands in src/posts or src/drafts.
    dir: null,
    slug: '',
    originalSlug: null,
    sha: null,
    title: '',
    description: '',
    aiAuthorship: '',
    aiReason: '',
    date: nowLocal(),
    body: '',
    slugTouched: false,
  }
  pristine.value = snapshot(form.value)
  activeRecoveryKey.value = `${RECOVERY_PREFIX}new`
  view.value = 'edit'
  notice.value = ''
}

function editPost(post) {
  form.value = {
    kind: 'post',
    dir: post.dir,
    slug: post.slug,
    originalSlug: post.slug,
    sha: post.sha,
    title: post.title,
    description: post.description,
    aiAuthorship: post.aiAuthorship || '',
    aiReason: post.aiReason || '',
    date: toLocalInput(post.date),
    body: post.body,
    slugTouched: true,
  }
  pristine.value = snapshot(form.value)
  activeRecoveryKey.value = `${RECOVERY_PREFIX}${post.dir}/${post.slug}`
  view.value = 'edit'
  notice.value = ''
}

function newNowEvent() {
  const id = `now-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`
  form.value = {
    kind: 'now',
    id,
    originalId: null,
    title: { en: '', zh: '' },
    status: 'active',
    startedAt: nowLocal(),
    updatedAt: '',
    finishedAt: '',
    details: { en: '', zh: '' },
  }
  pristine.value = snapshot(form.value)
  activeRecoveryKey.value = `${RECOVERY_PREFIX}now/${id}`
  tab.value = 'now'
  view.value = 'edit'
  notice.value = ''
}

function editNowEvent(event) {
  form.value = {
    kind: 'now',
    id: event.id,
    originalId: event.id,
    title: typeof event.title === 'object'
      ? { en: event.title.en || '', zh: event.title.zh || '' }
      : { en: event.title || '', zh: '' },
    status: event.status || 'active',
    startedAt: event.startedAt ? toLocalInput(event.startedAt) : '',
    updatedAt: event.updatedAt || '',
    finishedAt: event.finishedAt ? toLocalInput(event.finishedAt) : '',
    details: typeof event.details === 'object'
      ? { en: event.details.en || '', zh: event.details.zh || '' }
      : { en: event.details || '', zh: '' },
  }
  pristine.value = snapshot(form.value)
  activeRecoveryKey.value = `${RECOVERY_PREFIX}now/${event.id}`
  tab.value = 'now'
  view.value = 'edit'
  notice.value = ''
}

const isDraft = computed(() => form.value?.dir === DRAFTS_DIR)
const isPublished = computed(() => form.value?.dir === POSTS_DIR)

function backToList() {
  if (isDirty.value && !confirm('Discard unsaved changes?')) return
  // An explicit discard means exactly that — don't offer it back later.
  dropRecovery(activeRecoveryKey.value)
  form.value = null
  activeRecoveryKey.value = null
  view.value = 'list'
  notice.value = ''
}

function onTitleInput() {
  // Auto-slug until the field is edited by hand, then leave it alone —
  // renaming a published post changes its URL.
  if (!form.value.slugTouched) form.value.slug = slugify(form.value.title).slice(0, AUTO_SLUG_LIMIT)
}

/**
 * A draft only needs enough to identify it, so half-written ideas can be
 * parked. Publishing enforces the full set, since that's what the build reads.
 */
function validate(d, targetDir) {
  if (!d) return null
  if (d.aiAuthorship && !aiAuthorshipLabel(d.aiAuthorship)) return 'Choose a supported AI authorship label.'
  if (!d.title.trim()) return 'A title is required.'
  if (!d.slug.trim()) return 'A slug is required.'
  if (!/^[a-z0-9][a-z0-9-]*$/.test(d.slug)) return 'The slug can only use lowercase letters, numbers and dashes.'

  if (targetDir === POSTS_DIR) {
    if (!d.date) return 'A publish date is required.'
    if (!d.body.trim()) return 'The post body is empty.'
  }

  const siblings = targetDir === DRAFTS_DIR ? drafts.value : posts.value
  const noun = targetDir === DRAFTS_DIR ? 'draft' : 'post'
  const clash = siblings.some(
    (p) => p.slug === d.slug && !(d.dir === targetDir && p.slug === d.originalSlug),
  )
  if (clash) return `A ${noun} with the slug "${d.slug}" already exists.`
  return null
}

function validateNowEvent(d) {
  if (!d || d.kind !== 'now') return null
  if (!d.title.en.trim() || !d.title.zh.trim()) return 'English and Chinese titles are required.'
  if (!['active', 'recurring', 'paused', 'finished'].includes(d.status)) return 'Choose a valid status.'
  if (d.status === 'finished' && !d.finishedAt) return 'Add a finish date for a finished event.'
  if (!d.details.en.trim() || !d.details.zh.trim()) return 'English and Chinese details are required.'
  return null
}

// Drives the Publish button's disabled state and tooltip.
const validation = computed(() => validate(form.value, POSTS_DIR))
const draftValidation = computed(() => validate(form.value, DRAFTS_DIR))
const nowValidation = computed(() => validateNowEvent(form.value))

function commitMessage(d, targetDir) {
  const title = d.title.trim()
  if (targetDir === DRAFTS_DIR) return `content: ${d.dir === DRAFTS_DIR ? 'update' : 'save'} draft "${title}"`
  if (d.dir === DRAFTS_DIR) return `content: publish "${title}"`
  return `${d.dir ? 'content: update' : 'content: add'} post "${title}"`
}

// Production moves and publication happen atomically in D1. Local development
// retains the file-based editor and its existing create/delete behavior.
async function saveTo(targetDir) {
  if (saving.value) return false

  const d = form.value
  const problem = validate(d, targetDir)
  if (problem) {
    error.value = problem
    return false
  }

  saving.value = true
  error.value = ''
  notice.value = ''

  const moved = d.dir && (d.dir !== targetDir || d.originalSlug !== d.slug)
  const from = moved ? { dir: d.dir, slug: d.originalSlug, sha: d.sha } : null

  try {
    const result = await putFile({
      path: `${targetDir}/${d.slug}.md`,
      base64: encodeBase64(buildMarkdown(d)),
      message: commitMessage(d, targetDir),
      // Local moves create a new file; D1 moves keep the expected revision.
      sha: moved && localAdmin.value ? undefined : d.sha || undefined,
      originalPath: !localAdmin.value && from ? `${from.dir}/${from.slug}.md` : undefined,
    })

    if (from && localAdmin.value) {
      await deleteFile({
        path: `${from.dir}/${from.slug}.md`,
        sha: from.sha,
        message: from.dir === targetDir
          ? `content: rename ${from.dir === DRAFTS_DIR ? 'draft' : 'post'} to "${d.slug}"`
          : `content: clear draft "${from.slug}" after publishing`,
      })
    }

    d.sha = result.content.sha
    d.dir = targetDir
    d.originalSlug = d.slug
    pristine.value = snapshot(d)
    notice.value = targetDir === DRAFTS_DIR
      ? 'Draft saved. Only you can access it until it is published.'
      : localAdmin.value ? 'Saved locally. Use the live editor to publish online.' : 'Published. The post is live.'
    await loadPosts()
    return true
  } catch (err) {
    // 409 means the file moved under us: someone (or a git push) changed it
    // after this editor loaded its sha.
    if (err.status === 409) {
      error.value = 'This post changed since you opened it. Reload the list and reapply your edit.'
    } else {
      handleAuthError(err)
    }
    return false
  } finally {
    saving.value = false
  }
}

const save = () => saveTo(isPublished.value ? POSTS_DIR : DRAFTS_DIR)
const publish = () => saveTo(POSTS_DIR)

function eventFromForm(d) {
  return {
    id: d.id,
    title: { en: d.title.en.trim(), zh: d.title.zh.trim() },
    status: d.status,
    startedAt: d.startedAt ? toIsoWithOffset(d.startedAt) : '',
    updatedAt: toIsoWithOffset(nowLocal()),
    finishedAt: d.status === 'finished' && d.finishedAt ? toIsoWithOffset(d.finishedAt) : '',
    details: { en: d.details.en.trim(), zh: d.details.zh.trim() },
  }
}

async function commitNowEvents(events, message) {
  if (!nowSha.value) throw new Error('The Now file is not loaded. Reload the admin page and try again.')

  const updatedAt = toIsoWithOffset(nowLocal())
  const result = await putFile({
    path: NOW_PATH,
    base64: encodeBase64(`${JSON.stringify({ updatedAt, events }, null, 2)}\n`),
    message,
    sha: nowSha.value,
  })
  nowEvents.value = events
  nowSha.value = result.content.sha
}

async function saveNowEvent() {
  if (saving.value) return false

  const d = form.value
  const problem = validateNowEvent(d)
  if (problem) {
    error.value = problem
    return false
  }

  saving.value = true
  error.value = ''
  notice.value = ''

  const event = eventFromForm(d)
  const index = nowEvents.value.findIndex((item) => item.id === d.originalId)
  const events = [...nowEvents.value]
  if (index === -1) events.push(event)
  else events.splice(index, 1, event)

  try {
    await commitNowEvents(
      events,
      `content: ${d.originalId ? 'update' : 'add'} now event "${event.title.en}"`,
    )
    d.originalId = d.id
    d.title = { ...event.title }
    d.status = event.status
    d.updatedAt = event.updatedAt
    d.finishedAt = event.finishedAt ? toLocalInput(event.finishedAt) : ''
    d.details = { ...event.details }
    pristine.value = snapshot(d)
    notice.value = localAdmin.value ? 'Now event saved to the local file.' : 'Now event saved. Cloudflare Pages will rebuild in a minute or two.'
    return true
  } catch (err) {
    if (err.status === 409 || err.status === 422) {
      error.value = 'The Now file changed in the repo since you opened it. Reload the list and reapply your edit.'
    } else {
      handleAuthError(err)
    }
    return false
  } finally {
    saving.value = false
  }
}

/** Publishes straight from the list, reusing the editor's validation. */
async function publishDraft(item) {
  if (!confirm(`Publish "${item.title}"? ${localAdmin.value ? 'This moves it into src/posts locally.' : 'This publishes it immediately.'}`)) return
  editPost(item)
  if (await saveTo(POSTS_DIR)) {
    form.value = null
    view.value = 'list'
    tab.value = 'posts'
  }
  // On failure the editor stays open with the reason, so it can be fixed.
}

async function removePost(post) {
  if (!post) return false
  const noun = post.dir === DRAFTS_DIR ? 'draft' : 'post'
  if (!confirm(`Delete "${post.title}"? ${localAdmin.value ? 'This deletes the local file.' : 'This removes it from the site. Earlier revisions are retained.'}`)) return false
  error.value = ''
  try {
    await deleteFile({
      path: `${post.dir}/${post.slug}.md`,
      sha: post.sha,
      message: `content: delete ${noun} "${post.title}"`,
    })
    const list = post.dir === DRAFTS_DIR ? drafts : posts
    list.value = list.value.filter((p) => p.slug !== post.slug)
    notice.value = `Deleted "${post.title}".`
    return true
  } catch (err) {
    handleAuthError(err)
    return false
  }
}

async function deleteCurrent() {
  const list = isDraft.value ? drafts.value : posts.value
  const post = list.find((p) => p.slug === form.value.originalSlug)
  if (await removePost(post)) {
    dropRecovery(activeRecoveryKey.value)
    form.value = null
    activeRecoveryKey.value = null
    view.value = 'list'
  }
}

async function removeNowEvent(event) {
  if (!event || saving.value) return false
  const title = event.title?.en || event.title || event.id
  if (!confirm(`Delete "${title}"? ${localAdmin.value ? 'This updates the local file.' : 'This commits the change to main and rebuilds the site.'}`)) return false

  saving.value = true
  error.value = ''
  notice.value = ''
  try {
    await commitNowEvents(
      nowEvents.value.filter((item) => item.id !== event.id),
      `content: delete now event "${title}"`,
    )
    notice.value = `Deleted "${title}".`
    return true
  } catch (err) {
    if (err.status === 409 || err.status === 422) {
      error.value = 'The Now file changed in the repo. Reload the list and try again.'
    } else {
      handleAuthError(err)
    }
    return false
  } finally {
    saving.value = false
  }
}

async function deleteCurrentNow() {
  const event = nowEvents.value.find((item) => item.id === form.value.originalId)
  if (await removeNowEvent(event)) {
    dropRecovery(activeRecoveryKey.value)
    form.value = null
    activeRecoveryKey.value = null
    view.value = 'list'
  }
}

function onMediaInsert(payload) {
  editor.value?.insertMedia(payload)
  mediaOpen.value = false
}

function displayDate(iso) {
  if (!iso) return ''
  const [y, m, d] = iso.slice(0, 10).split('-')
  const time = iso.slice(11, 16)
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
  return `${months[Number(m) - 1]} ${Number(d)}, ${y} · ${time}`
}
</script>

<template>
  <div class="min-h-screen bg-bg">
    <div class="max-w-5xl mx-auto px-6 py-10">
      <!-- header -->
      <header class="flex items-center gap-4 mb-8">
        <RouterLink to="/" class="text-sm font-mono text-muted hover:text-fg transition-colors no-underline">
          leodeng.dev
        </RouterLink>
        <span class="text-muted/90">/</span>
        <h1 class="text-sm font-mono text-fg">admin</h1>

        <div v-if="session && !localAdmin" class="ml-auto flex items-center gap-3">
          <img v-if="session.avatar" :src="session.avatar" alt="" class="w-6 h-6 rounded-full" />
          <span class="text-xs font-mono text-muted hidden sm:inline">@{{ session.login }}</span>
          <button
            type="button"
            class="text-xs text-muted hover:text-fg transition-colors"
            @click="signOut"
          >Sign out</button>
        </div>
      </header>

      <p v-if="localAdmin" class="mb-5 rounded-lg border border-accent/25 bg-accent/5 px-4 py-3 text-sm text-fg">
        Local editor. Content saves update files on this computer. Media uploads go to the live R2 bucket.
        Commit and push your content changes when you want to publish them.
      </p>
      <p v-if="error" class="mb-5 text-sm text-red-400 bg-red-500/10 border border-red-500/20 rounded-lg px-4 py-3">
        {{ error }}
      </p>
      <p v-if="notice" class="mb-5 text-sm text-accent bg-accent/10 border border-accent/20 rounded-lg px-4 py-3">
        {{ notice }}
      </p>

      <!-- booting -->
      <p v-if="booting" class="text-sm text-muted font-mono">Checking session…</p>

      <!-- signed out -->
      <section v-else-if="!session" class="max-w-md mx-auto text-center py-20">
        <h2 class="text-lg font-semibold text-fg mb-2">Sign in to edit</h2>
        <p class="text-sm text-muted mb-8">
          GitHub is the only way in. There is no password to guess, and only allowlisted
          accounts get a session.
        </p>
        <button
          type="button"
          class="inline-flex items-center gap-2.5 h-11 px-5 rounded-lg bg-fg text-bg text-sm font-medium
                 hover:opacity-90 transition-opacity"
          @click="signIn"
        >
          <svg viewBox="0 0 24 24" fill="currentColor" class="w-4 h-4">
            <path d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.531 1.032 1.531 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z" />
          </svg>
          Continue with GitHub
        </button>
      </section>

      <!-- post list -->
      <section v-else-if="view === 'list'">
        <!-- Unsaved work from a previous visit, mirrored to localStorage. -->
        <div
          v-for="entry in recoveries"
          :key="entry.key"
          class="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-accent/20 bg-accent/5 px-4 py-3"
        >
          <div class="min-w-0 flex-1">
            <p class="text-sm text-fg truncate">
              Unsaved changes to “{{ entry.form.kind === 'now' ? (entry.form.title?.en || entry.form.title || 'Untitled') : (entry.form.title || 'Untitled') }}”
            </p>
            <p class="text-xs font-mono text-muted/90 mt-0.5">
              kept on this device · {{ savedAgo(entry.savedAt) }}
            </p>
          </div>
          <div class="flex items-center gap-3 shrink-0">
            <button
              type="button"
              class="h-8 px-3 rounded-md bg-accent-strong text-white text-xs font-medium hover:brightness-110 transition-colors"
              @click="restoreRecovery(entry)"
            >Restore</button>
            <button
              type="button"
              class="text-xs text-muted/90 hover:text-red-400 transition-colors"
              @click="dropRecovery(entry.key)"
            >Discard</button>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-3 mb-6">
          <div class="flex flex-wrap items-center gap-1">
            <button
              v-for="option in [{ key: 'posts', label: 'Posts', count: posts.length },
                                { key: 'drafts', label: 'Drafts', count: drafts.length },
                                { key: 'now', label: 'Now', count: nowEvents.length },
                                { key: 'projects', label: 'Projects', count: null },
                                { key: 'shelf', label: 'Shelf', count: null },
                                { key: 'cds', label: 'CDs', count: null },
                                { key: 'stack', label: 'Stack', count: null },
                                { key: 'gallery', label: 'Gallery', count: null },
                                { key: 'daily-ai', label: 'Daily AI', count: null }]"
              :key="option.key"
              type="button"
              class="h-8 px-3 rounded-md text-xs font-mono uppercase tracking-widest transition-colors"
              :class="tab === option.key
                ? 'text-fg bg-fg/5'
                : 'text-muted/90 hover:text-fg'"
              @click="selectTab(option.key)"
            >
              {{ option.label }}
              <span v-if="option.count != null" class="ml-1.5 text-muted/90 normal-case tracking-normal">{{ option.count }}</span>
            </button>
          </div>
          <div class="ml-auto flex items-center gap-2">
            <button
              type="button"
              v-if="!['now', 'projects', 'shelf', 'cds', 'gallery', 'daily-ai', 'stack'].includes(tab)"
              class="h-9 px-3 rounded-md border border-fg/10 text-sm text-muted hover:text-fg hover:border-fg/20 transition-colors"
              @click="mediaOpen = true"
            >Media</button>
            <button
              type="button"
              v-if="!['projects', 'shelf', 'cds', 'gallery', 'daily-ai', 'stack'].includes(tab)"
              class="h-9 px-4 rounded-md bg-accent-strong text-white text-sm font-medium hover:brightness-110 transition-colors"
              @click="tab === 'now' ? newNowEvent() : newPost()"
            >{{ tab === 'now' ? 'New event' : 'New post' }}</button>
          </div>
        </div>

        <DailyAiManager v-if="tab === 'daily-ai'" />
        <GalleryManager v-else-if="tab === 'gallery'" @dirty-change="galleryDirty = $event" @busy-change="galleryBusy = $event" />
        <StackManager v-else-if="tab === 'stack'" @dirty-change="stackDirty = $event" @busy-change="stackBusy = $event" />
        <ShelfManager v-else-if="tab === 'shelf'" @dirty-change="shelfDirty = $event" />
        <CdManager v-else-if="tab === 'cds'" @busy-change="cdsBusy = $event" />
        <ProjectManager v-else-if="tab === 'projects'" @dirty-change="projectDirty = $event" />

        <template v-else-if="tab === 'now'">
          <p v-if="loadingNow" class="text-sm text-muted font-mono">Loading Now events…</p>
          <p v-else-if="!nowEvents.length" class="text-sm text-muted/90 italic py-10">
            No Now events yet.
          </p>

          <ul v-else class="flex flex-col">
            <li
              v-for="event in nowEvents"
              :key="event.id"
              class="group flex items-start gap-4 py-4 border-b border-fg/5"
            >
              <button type="button" class="flex-1 min-w-0 text-left" @click="editNowEvent(event)">
                <h3 class="text-fg font-semibold text-sm group-hover:text-accent transition-colors truncate">
                  {{ event.title?.en || event.title }}
                </h3>
                <p v-if="event.details" class="text-xs text-muted mt-1 line-clamp-2">{{ event.details?.en || event.details }}</p>
                <p class="text-xs font-mono text-muted/90 mt-1.5">
                  {{ { active: 'Active', recurring: 'Ongoing', paused: 'Paused', finished: 'Finished' }[event.status] || 'Active' }}
                  <template v-if="event.status === 'finished' && event.finishedAt">
                    · finished {{ displayDate(event.finishedAt) }}
                  </template>
                  <template v-else-if="event.startedAt">
                    · started {{ displayDate(event.startedAt) }}
                  </template>
                </p>
              </button>
              <div class="flex items-center gap-3 shrink-0 pt-0.5">
                <a
                  href="/now"
                  target="_blank"
                  rel="noopener"
                  class="text-xs text-muted/90 hover:text-fg transition-colors no-underline"
                >View</a>
                <button
                  type="button"
                  class="text-xs text-muted/90 hover:text-red-400 transition-colors"
                  @click="removeNowEvent(event)"
                >Delete</button>
              </div>
            </li>
          </ul>
        </template>

        <template v-else>
        <p v-if="loadingPosts" class="text-sm text-muted font-mono">Loading posts…</p>
        <p v-else-if="!items.length" class="text-sm text-muted/90 italic py-10">
          {{ tab === 'drafts' ? 'No drafts. Start a post and hit “Save draft” to park it here.' : 'No posts yet.' }}
        </p>

        <ul v-else class="flex flex-col">
          <li
            v-for="post in items"
            :key="post.slug"
            class="group flex items-start gap-4 py-4 border-b border-fg/5"
          >
            <button type="button" class="flex-1 min-w-0 text-left" @click="editPost(post)">
              <h3 class="text-fg font-semibold text-sm group-hover:text-accent transition-colors truncate">
                {{ post.title }}
              </h3>
              <p v-if="post.description" class="text-xs text-muted mt-1 line-clamp-2">{{ post.description }}</p>
              <p class="text-xs font-mono text-muted/90 mt-1.5">
                <span v-if="aiAuthorshipLabel(post.aiAuthorship)" class="text-accent">{{ aiAuthorshipLabel(post.aiAuthorship) }} · </span>
                {{ displayDate(post.date) }} ·
                <template v-if="post.dir === DRAFTS_DIR">{{ post.slug }}.md · not published</template>
                <template v-else>/blog/{{ post.slug }}</template>
              </p>
            </button>
            <div class="flex items-center gap-3 shrink-0 pt-0.5">
              <a
                v-if="post.dir !== DRAFTS_DIR"
                :href="`/blog/${post.slug}`"
                target="_blank"
                rel="noopener"
                class="text-xs text-muted/90 hover:text-fg transition-colors no-underline"
              >View</a>
              <button
                v-else
                type="button"
                class="text-xs text-accent-soft hover:text-accent transition-colors"
                @click="publishDraft(post)"
              >Publish</button>
              <button type="button" class="text-xs text-muted/90 hover:text-red-400 transition-colors" @click="removePost(post)">
                Delete
              </button>
            </div>
          </li>
        </ul>
        </template>
      </section>

      <!-- editor -->
      <section v-else-if="form?.kind === 'post'">
        <div class="flex items-center gap-3 mb-6">
          <button
            type="button"
            class="text-sm font-mono text-muted hover:text-fg transition-colors"
            @click="backToList"
          >← Posts</button>
          <span v-if="isDraft" class="text-xs font-mono text-muted/90 border border-fg/10 rounded px-1.5 py-0.5">
            draft
          </span>
          <span v-if="isDirty" class="text-xs font-mono text-accent">unsaved</span>
          <div class="ml-auto flex items-center gap-2">
            <!-- Only offered while the post is unpublished, so "save draft" can
                 never quietly pull a live post off the site. -->
            <button
              v-if="!isPublished"
              type="button"
              :disabled="saving || !!draftValidation"
              :title="draftValidation || 'Save to src/drafts without publishing (ctrl+S)'"
              class="h-9 px-4 rounded-md border border-fg/15 text-sm text-muted hover:text-fg hover:border-fg/25
                     disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              @click="saveTo(DRAFTS_DIR)"
            >Save draft</button>
            <button
              type="button"
              :disabled="saving || !!validation"
              :title="validation || (localAdmin ? 'Save locally (ctrl+S)' : 'Commit to main (ctrl+S)')"
              class="h-9 px-4 rounded-md bg-accent-strong text-white text-sm font-medium hover:brightness-110
                     disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              @click="publish"
            >{{ saving ? 'Publishing…' : isPublished ? 'Update' : 'Publish' }}</button>
          </div>
        </div>

        <div class="grid gap-4 mb-5">
          <label class="flex flex-col gap-1.5">
            <span class="text-xs font-mono text-muted uppercase tracking-wider">Title</span>
            <input
              v-model="form.title"
              type="text"
              placeholder="How I broke my homelab again"
              class="h-11 px-3 rounded-md bg-surface border border-fg/10 text-base text-fg
                     outline-none focus:border-accent/50 placeholder:text-muted/90"
              @input="onTitleInput"
            />
          </label>

          <div class="grid sm:grid-cols-2 gap-4">
            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">Slug</span>
              <input
                v-model="form.slug"
                type="text"
                :aria-describedby="slugTruncated ? 'slug-preview slug-truncation-warning' : 'slug-preview'"
                class="h-10 px-3 rounded-md bg-surface border border-fg/10 font-mono text-sm text-fg
                       outline-none focus:border-accent/50"
                @input="form.slugTouched = true"
              />
              <span id="slug-preview" class="text-xs font-mono text-muted/90">/blog/{{ form.slug || '…' }}</span>
              <span v-if="slugTruncated" id="slug-truncation-warning" role="status" class="text-xs text-highlight">
                The generated slug was cut to {{ AUTO_SLUG_LIMIT }} characters. You can edit it above to use a shorter, complete phrase.
              </span>
            </label>

            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">Publish date &amp; time</span>
              <input
                v-model="form.date"
                type="datetime-local"
                class="h-10 px-3 rounded-md bg-surface border border-fg/10 font-mono text-sm text-fg
                       outline-none focus:border-accent/50"
              />
              <span class="text-xs font-mono text-muted/90">saved as {{ toIsoWithOffset(form.date || nowLocal()) }}</span>
            </label>
          </div>

          <label class="flex flex-col gap-1.5">
            <span class="text-xs font-mono text-muted uppercase tracking-wider">Description</span>
            <textarea
              v-model="form.description"
              rows="2"
              placeholder="The one-line summary that shows on the blog index and in link previews."
              class="px-3 py-2.5 rounded-md bg-surface border border-fg/10 text-sm text-text resize-y
                     outline-none focus:border-accent/50 placeholder:text-muted/90"
            />
          </label>
        </div>

        <fieldset class="border border-fg/10 rounded-md p-4 mb-5 space-y-4">
          <legend class="px-2 text-xs font-mono text-muted uppercase tracking-wider">Writing authorship</legend>
          <label class="flex flex-col gap-1.5">
            <span class="text-sm text-fg">Writing label</span>
            <select v-model="form.aiAuthorship" aria-describedby="ai-authorship-help" class="h-11 px-3 rounded-md bg-surface border border-fg/10 text-sm text-fg outline-none focus:border-accent/50">
              <option value="">No label</option>
              <option v-for="(label, value) in AI_AUTHORSHIP_LABELS" :key="value" :value="value">{{ label }}</option>
            </select>
            <span id="ai-authorship-help" class="text-xs text-muted">Labels appear inside the article and in its RSS content. Choose "Entirely written by me" only if no AI was involved, including grammar checks.</span>
          </label>
          <label v-if="usesAiWriting(form.aiAuthorship)" class="flex flex-col gap-1.5">
            <span class="text-sm text-fg">Why I used AI (optional)</span>
            <textarea v-model="form.aiReason" rows="2" placeholder="Explain why you used AI for this post, if you want to."
              class="px-3 py-2.5 rounded-md bg-surface border border-fg/10 text-sm text-fg resize-y outline-none focus:border-accent/50" />
            <span class="text-xs text-muted">This note is public. Leave it blank to show only the label.</span>
          </label>
          <AiAuthorship :value="form.aiAuthorship" :reason="form.aiReason" />
        </fieldset>

        <MarkdownEditor
          ref="editor"
          v-model="form.body"
          @request-media="mediaOpen = true"
          @save="save"
        />

        <div class="flex items-center gap-4 mt-4">
          <p v-if="localAdmin" class="text-xs text-muted/90">
            Saves write to <code class="font-mono">{{ isPublished ? POSTS_DIR : DRAFTS_DIR }}/{{ form.slug || 'slug' }}.md</code>
            on this computer. Publishing a draft moves it into <code class="font-mono">{{ POSTS_DIR }}</code> locally.
          </p>
          <p v-else class="text-xs text-muted/90">
            Publishing saves directly to the live site. Earlier revisions are retained.
            <template v-if="!isPublished">Drafts stay private until you publish them.</template>
          </p>
          <button
            v-if="form.originalSlug"
            type="button"
            class="ml-auto text-xs text-muted/90 hover:text-red-400 transition-colors shrink-0"
            @click="deleteCurrent"
          >Delete {{ isDraft ? 'draft' : 'post' }}</button>
        </div>
      </section>

      <!-- Now editor. It deliberately reuses the post editor's controls,
           spacing and feedback instead of introducing a second admin style. -->
      <section v-else-if="form?.kind === 'now'">
        <div class="flex items-center gap-3 mb-6">
          <button
            type="button"
            class="text-sm font-mono text-muted hover:text-fg transition-colors"
            @click="backToList"
          >← Now</button>
          <span v-if="isDirty" class="text-xs font-mono text-accent">unsaved</span>
          <div class="ml-auto flex items-center gap-2">
            <button
              type="button"
              :disabled="saving || !!nowValidation"
              :title="nowValidation || (localAdmin ? 'Save locally' : 'Commit to main')"
              class="h-9 px-4 rounded-md bg-accent-strong text-white text-sm font-medium hover:brightness-110
                     disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
              @click="saveNowEvent"
            >{{ saving ? 'Saving…' : form.originalId ? 'Update' : 'Add event' }}</button>
          </div>
        </div>

        <div class="grid gap-4 mb-5">
          <div class="grid sm:grid-cols-2 gap-4">
            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">English title</span>
              <input
                v-model="form.title.en"
                type="text"
                placeholder="What I am working on"
                class="h-11 px-3 rounded-md bg-surface border border-fg/10 text-base text-fg
                       outline-none focus:border-accent/50 placeholder:text-muted/90"
              />
            </label>
            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">Chinese title</span>
              <input
                v-model="form.title.zh"
                type="text"
                placeholder="我最近在做什么"
                class="h-11 px-3 rounded-md bg-surface border border-fg/10 text-base text-fg
                       outline-none focus:border-accent/50 placeholder:text-muted/90"
              />
            </label>
          </div>

          <div class="grid sm:grid-cols-2 gap-4">
            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">Status</span>
              <select
                v-model="form.status"
                class="h-10 px-3 rounded-md bg-surface border border-fg/10 font-mono text-sm text-fg
                       outline-none focus:border-accent/50"
              >
                <option value="active">Active</option>
                <option value="recurring">Ongoing</option>
                <option value="paused">Paused</option>
                <option value="finished">Finished</option>
              </select>
              <span class="text-xs font-mono text-muted/90">Controls which section contains the event.</span>
            </label>

            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">Start date &amp; time</span>
              <input
                v-model="form.startedAt"
                type="datetime-local"
                class="h-10 px-3 rounded-md bg-surface border border-fg/10 font-mono text-sm text-fg
                       outline-none focus:border-accent/50"
              />
              <span class="text-xs font-mono text-muted/90">Optional for activities without a meaningful start date.</span>
            </label>
          </div>

          <div v-if="form.status === 'finished'" class="grid sm:grid-cols-2 gap-4">
            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">Finish date &amp; time</span>
              <input
                v-model="form.finishedAt"
                type="datetime-local"
                class="h-10 px-3 rounded-md bg-surface border border-fg/10 font-mono text-sm text-fg
                       outline-none focus:border-accent/50"
              />
              <span class="text-xs font-mono text-muted/90">Required for finished events.</span>
            </label>
          </div>

          <div class="grid sm:grid-cols-2 gap-4">
            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">English details</span>
              <textarea
                v-model="form.details.en"
                rows="5"
                placeholder="Describe the activity. Markdown links such as [blog](/blog) work here."
                class="px-3 py-2.5 rounded-md bg-surface border border-fg/10 text-sm text-text resize-y
                       outline-none focus:border-accent/50 placeholder:text-muted/90"
              />
            </label>
            <label class="flex flex-col gap-1.5">
              <span class="text-xs font-mono text-muted uppercase tracking-wider">Chinese details</span>
              <textarea
                v-model="form.details.zh"
                rows="5"
                placeholder="描述这项活动。支持 [博客](/blog) 这样的 Markdown 链接。"
                class="px-3 py-2.5 rounded-md bg-surface border border-fg/10 text-sm text-text resize-y
                       outline-none focus:border-accent/50 placeholder:text-muted/90"
              />
            </label>
          </div>
        </div>

        <div class="flex items-center gap-4 mt-4">
          <p v-if="localAdmin" class="text-xs text-muted/90">Saving updates <code class="font-mono">{{ NOW_PATH }}</code> locally.</p>
          <p v-else class="text-xs text-muted/90">
            Saving commits <code class="font-mono">{{ NOW_PATH }}</code> to
            <code class="font-mono">main</code>, records the update time, and rebuilds <code class="font-mono">/now</code>.
          </p>
          <button
            v-if="form.originalId"
            type="button"
            class="ml-auto text-xs text-muted/90 hover:text-red-400 transition-colors shrink-0"
            @click="deleteCurrentNow"
          >Delete event</button>
        </div>
      </section>
    </div>

    <MediaManager
      :open="mediaOpen"
      :insertable="view === 'edit' && form?.kind === 'post'"
      @close="mediaOpen = false"
      @insert="onMediaInsert"
    />
  </div>
</template>
