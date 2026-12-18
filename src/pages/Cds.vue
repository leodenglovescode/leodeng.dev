<script setup>
import { computed, onMounted, ref } from 'vue'
import ShelfArtwork from '../components/ShelfArtwork.vue'
import { cdArtworkItem, cdEdition, cdReleaseUrl } from '../utils/cds.js'
import { cdCollection, initialCdCollection } from '../utils/cdContent.js'
import { useLocale } from '../utils/i18n.js'

const { t, localePath } = useLocale('cds')
const query = ref('')
const loading = ref(false)
const failed = ref(false)
const order = new Intl.Collator('en', { sensitivity: 'base', numeric: true })
const items = computed(() => cdCollection.value.items)
const visibleItems = computed(() => {
  const term = query.value.trim().toLowerCase()
  return items.value.filter(item => `${item.artist} ${item.title} ${cdEdition(item)}`.toLowerCase().includes(term))
    .sort((a, b) => order.compare(a.artist, b.artist) || order.compare(a.title, b.title) || order.compare(a.date, b.date))
})

async function loadCollection() {
  if (import.meta.env.DEV) return
  loading.value = true
  failed.value = false
  try {
    const response = await fetch('/api/content/public/cds', { signal: AbortSignal.timeout(5000) })
    if (!response.ok) throw new Error()
    const data = response.status === 204 ? initialCdCollection : await response.json()
    if (!Array.isArray(data.items)) throw new Error()
    cdCollection.value = data
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

onMounted(loadCollection)
</script>

<template>
  <section class="pt-20 sm:pt-32 pb-20">
    <header>
      <RouterLink :to="localePath('/shelf')" class="mb-4 inline-block font-mono text-xs text-muted hover:text-accent">← {{ t('shelf') }}</RouterLink>
      <h1 class="mb-4 text-4xl font-semibold tracking-tight text-fg sm:text-5xl">{{ t('title') }}</h1>
      <p class="max-w-lg text-[15px] leading-relaxed text-muted">{{ t('intro') }}</p>
    </header>

    <div v-if="items.length" class="mb-5 mt-8 flex flex-wrap items-center justify-between gap-3 border-b border-fg/10 pb-3">
      <p class="font-mono text-xs text-muted" role="status">{{ t(visibleItems.length === 1 ? 'one' : 'count', { count: visibleItems.length }) }}</p>
      <input v-model="query" type="search" :aria-label="t('search')" :placeholder="t('search')"
        class="w-full rounded border border-fg/15 bg-transparent px-3 py-2 text-sm text-fg focus-visible:outline-2 focus-visible:outline-accent sm:w-56" />
    </div>

    <div v-if="loading && !items.length" class="mt-8 border-y border-fg/10 py-10 text-sm text-muted" role="status">{{ t('loading') }}</div>
    <p v-if="failed" class="mt-8 text-sm text-muted" role="status">
      {{ t('failed') }} <button type="button" class="text-accent underline underline-offset-4" @click="loadCollection">{{ t('retry') }}</button>
    </p>

    <div v-if="!loading && !failed && !items.length" class="mt-9 rounded-lg border border-fg/10 bg-surface/40 px-5 py-12 text-center sm:py-16">
      <div class="empty-case mx-auto mb-6" aria-hidden="true"><span></span></div>
      <p class="text-sm text-muted">{{ t('empty') }}</p>
    </div>
    <p v-if="items.length && !visibleItems.length" class="py-8 text-sm text-muted">{{ t('noMatches') }}</p>

    <ul v-if="visibleItems.length" class="grid grid-cols-2 gap-x-4 gap-y-8 min-[540px]:grid-cols-3 sm:gap-x-6">
      <li v-for="item in visibleItems" :key="item.musicBrainzId" class="min-w-0">
        <a :href="cdReleaseUrl(item)" class="release group block rounded-sm focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent">
          <div class="jewel-case">
            <ShelfArtwork :item="cdArtworkItem(item)" />
          </div>
          <h2 class="mt-3 wrap-break-word text-sm font-semibold leading-snug text-fg group-hover:text-accent">{{ item.title }} <span class="text-xs text-muted" aria-hidden="true">↗</span></h2>
          <p class="mt-1 text-xs text-fg/80">{{ item.artist }}</p>
          <p class="mt-1 wrap-break-word text-xs leading-relaxed text-muted">{{ cdEdition(item) }}</p>
          <span class="sr-only">{{ t('releaseLink') }}</span>
        </a>
      </li>
    </ul>

    <p v-if="items.length" class="mt-10 border-t border-fg/10 pt-4 text-xs text-muted">
      {{ t('metadata') }} <a href="https://musicbrainz.org/" class="underline underline-offset-4 hover:text-fg">MusicBrainz</a>.
      {{ t('covers') }} <a href="https://coverartarchive.org/" class="underline underline-offset-4 hover:text-fg">Cover Art Archive</a>.
    </p>
  </section>
</template>

<style scoped>
.jewel-case, .empty-case {
  border: 1px solid color-mix(in srgb, var(--color-fg) 16%, transparent);
  border-radius: 3px;
  background: color-mix(in srgb, var(--color-fg) 6%, var(--color-bg));
  box-shadow: inset 0 1px color-mix(in srgb, var(--color-fg) 15%, transparent), 0 4px 12px #0002;
  padding: 3px 3px 3px 8%;
  position: relative;
}
.jewel-case::before, .empty-case::before {
  content: '';
  position: absolute;
  inset: 3px auto 3px 2px;
  width: 4%;
  background: repeating-linear-gradient(90deg, transparent 0 1px, color-mix(in srgb, var(--color-fg) 16%, transparent) 1px 2px);
}
.jewel-case :deep(.shelf-artwork) { border-radius: 1px; box-shadow: none; }
.release:hover .jewel-case { border-color: var(--color-accent); }
.empty-case { width: 5.5rem; aspect-ratio: 1.08; padding: 0; display: grid; place-items: center; }
.empty-case span {
  width: 69%;
  aspect-ratio: 1;
  margin-left: 7%;
  border: 1px solid var(--color-accent);
  border-radius: 50%;
  background: radial-gradient(circle, transparent 0 10%, var(--color-accent-soft) 11% 17%, transparent 18%),
    conic-gradient(from 35deg, var(--color-accent-soft), transparent, var(--color-accent-soft), transparent, var(--color-accent-soft));
}
</style>
