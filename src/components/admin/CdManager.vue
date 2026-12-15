<script setup>
import { computed, onMounted, ref } from 'vue'
import { encodeBase64, getFile, putFile, searchCdReleases } from '../../utils/adminApi.js'
import { CDS_PATH, cdArtworkItem, cdEdition, cdReleaseUrl } from '../../utils/cds.js'
import { cdCollection, initialCdCollection } from '../../utils/cdContent.js'
import ShelfArtwork from '../ShelfArtwork.vue'

const emit = defineEmits(['busy-change'])
const query = ref('')
const artist = ref('')
const catalogNumber = ref('')
const results = ref([])
const page = ref(null)
const hasMore = ref(false)
const searching = ref(false)
const searchError = ref('')
let lastSearch

const items = ref([])
const savedIds = computed(() => new Set(items.value.map(item => item.musicBrainzId)))
const sha = ref(null)
const ready = ref(false)
const loading = ref(false)
const saving = ref(false)
const collectionError = ref('')
const status = ref('')

onMounted(loadCollection)

async function loadCollection() {
  loading.value = true
  collectionError.value = ''
  try {
    const file = await getFile(CDS_PATH)
    items.value = file ? JSON.parse(file.text).items : initialCdCollection.items
    sha.value = file?.sha ?? null
    ready.value = true
  } catch (error) {
    ready.value = false
    collectionError.value = error.message
  } finally {
    loading.value = false
  }
}

async function search(offset = null) {
  if (searching.value) return
  const filters = offset === null
    ? { query: query.value.trim(), artist: artist.value.trim(), catalogNumber: catalogNumber.value.trim() }
    : lastSearch
  if (!filters || (!filters.query && !filters.catalogNumber)) return
  searching.value = true
  searchError.value = ''
  try {
    const data = await searchCdReleases({ ...filters, offset: offset ?? 0 })
    results.value = data.items
    page.value = offset / 20
    hasMore.value = data.hasMore
    lastSearch = filters
  } catch (error) {
    searchError.value = error.message
  } finally {
    searching.value = false
  }
}

async function save(next, message) {
  if (!ready.value || saving.value || loading.value) return
  saving.value = true
  emit('busy-change', true)
  collectionError.value = ''
  status.value = ''
  const data = { items: next }
  try {
    const saved = await putFile({
      path: CDS_PATH,
      base64: encodeBase64(JSON.stringify(data, null, 2) + '\n'),
      sha: sha.value,
      message,
    })
    sha.value = saved.content.sha
    items.value = next
    cdCollection.value = data
    status.value = message
  } catch (error) {
    if (error.status === 409) ready.value = false
    collectionError.value = error.message
  } finally {
    saving.value = false
    emit('busy-change', false)
  }
}

function add(item) {
  if (!savedIds.value.has(item.musicBrainzId)) return save([...items.value, item], `Added “${item.title}” to the CD collection.`)
}

function remove(item) {
  if (confirm(`Remove “${item.title}” from the CD collection?`)) {
    return save(items.value.filter(entry => entry.musicBrainzId !== item.musicBrainzId), `Removed “${item.title}” from the CD collection.`)
  }
}
</script>

<template>
  <section class="space-y-6" aria-labelledby="cd-manager-heading">
    <header class="flex flex-wrap items-baseline justify-between gap-2">
      <h2 id="cd-manager-heading" class="text-xl font-semibold text-fg">CD collection</h2>
      <RouterLink to="/cds" class="text-sm text-accent hover:underline">View collection ↗</RouterLink>
    </header>

    <div class="rounded-lg border border-fg/15 bg-fg/[0.02] p-4 sm:p-5">
      <form class="grid gap-3 sm:grid-cols-2" @submit.prevent="search()">
        <label class="sm:col-span-2">Title, barcode or MusicBrainz release link
          <input v-model="query" type="search" maxlength="160" />
        </label>
        <label>Artist
          <input v-model="artist" type="search" maxlength="160" />
        </label>
        <label>Catalog number
          <input v-model="catalogNumber" type="search" maxlength="80" />
        </label>
        <button type="submit" class="action primary justify-self-start" :disabled="searching || (!query.trim() && !catalogNumber.trim())">{{ searching ? 'Searching…' : 'Search MusicBrainz' }}</button>
      </form>
      <p v-if="searchError" role="alert" class="mt-4 text-sm text-red-400">{{ searchError }}</p>
      <template v-if="page !== null">
        <p v-if="!results.length" role="status" class="mt-5 text-sm text-muted">No CD releases found on this page.</p>
        <ul v-else class="mt-5 divide-y divide-fg/10" aria-label="MusicBrainz release results">
          <li v-for="item in results" :key="item.musicBrainzId" class="flex flex-wrap items-center gap-3 py-3">
            <ShelfArtwork :item="cdArtworkItem(item)" class="w-12 shrink-0" />
            <div class="min-w-32 flex-1">
              <a :href="cdReleaseUrl(item)" target="_blank" rel="noopener noreferrer" class="text-sm font-medium text-fg hover:text-accent">{{ item.title }} ↗</a>
              <p class="text-xs text-muted">{{ item.artist }}</p>
              <p class="mt-1 text-xs text-muted">{{ cdEdition(item) }}</p>
            </div>
            <button type="button" class="action" :disabled="!ready || saving || loading || savedIds.has(item.musicBrainzId)" :aria-label="savedIds.has(item.musicBrainzId) ? undefined : 'Add ' + item.title" @click="add(item)">
              {{ savedIds.has(item.musicBrainzId) ? 'On shelf' : 'Add to shelf' }}
            </button>
          </li>
        </ul>
        <div v-if="page > 0 || hasMore" class="mt-3 flex items-center gap-3 text-xs text-muted">
          <button type="button" class="action" :disabled="searching || page === 0" @click="search((page - 1) * 20)">Previous</button>
          <span role="status">Page {{ page + 1 }}</span>
          <button type="button" class="action" :disabled="searching || !hasMore" @click="search((page + 1) * 20)">Next</button>
        </div>
      </template>
    </div>

    <section aria-labelledby="saved-cds-heading">
      <h3 id="saved-cds-heading" class="font-medium text-fg">On the shelf ({{ items.length }})</h3>
      <p v-if="loading || saving" role="status" class="mt-2 text-sm text-muted">{{ saving ? 'Saving collection…' : 'Loading collection…' }}</p>
      <p v-else-if="status" role="status" class="mt-2 text-sm text-accent">{{ status }}</p>
      <div v-if="collectionError" class="mt-2 flex flex-wrap items-center gap-3">
        <p role="alert" class="text-sm text-red-400">{{ collectionError }}</p>
        <button v-if="!ready" type="button" class="action" :disabled="loading" @click="loadCollection">Reload collection</button>
      </div>
      <p v-if="ready && !items.length" class="mt-2 text-sm text-muted">The collection is empty.</p>
      <ul class="mt-3 divide-y divide-fg/10">
        <li v-for="item in items" :key="item.musicBrainzId" class="flex flex-wrap items-center justify-between gap-3 py-3">
          <div class="min-w-32 flex-1">
            <p class="text-sm text-fg">{{ item.title }} · {{ item.artist }}</p>
            <p class="text-xs text-muted">{{ cdEdition(item) }}</p>
          </div>
          <button type="button" class="action" :disabled="!ready || saving || loading" :aria-label="'Remove ' + item.title" @click="remove(item)">Remove</button>
        </li>
      </ul>
    </section>
  </section>
</template>

<style scoped>
label { display: grid; gap: 0.4rem; color: var(--color-muted); font-size: var(--text-xs); }
input, .action { border: 1px solid color-mix(in srgb, var(--color-fg) 15%, transparent); border-radius: 0.35rem; padding: 0.5rem 0.75rem; }
input { min-width: 0; background: var(--color-bg); color: var(--color-fg); font-size: var(--text-sm); }
.action { color: var(--color-accent); font-size: var(--text-xs); min-height: 2.5rem; }
.action.primary { background: var(--color-accent-strong); color: white; }
.action:hover:not(:disabled) { border-color: var(--color-accent); }
.action:disabled { opacity: 0.5; }
:is(input, button, a):focus-visible { outline: 2px solid var(--color-accent); outline-offset: 2px; }
</style>
