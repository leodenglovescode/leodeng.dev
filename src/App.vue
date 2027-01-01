<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import Navbar from './components/Navbar.vue'
import CommandPalette from './components/CommandPalette.vue'
import VisitorConnection from './components/VisitorConnection.vue'
import { useLocale } from './utils/i18n.js'
import { GPS_CLOCK_ENABLED } from '../lib/clock.js'

const route = useRoute()
// /admin opts out of the navbar, footer and reading-width column.
const chrome = computed(() => route.meta?.chrome !== false)
const { t, localePath } = useLocale('common')
const simpleSiteUrl = computed(() => `${import.meta.env.DEV ? '/_legacy' : 'https://old.leodeng.dev'}${route.meta?.locale === 'zh' ? '/zh/' : '/'}`)

const socialLinks = [
  {
    label: 'RSS',
    url: '/feed',
    external: false,
    icon: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M4 11a9 9 0 0 1 9 9"/><path d="M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1"/></svg>`,
  },
  {
    label: 'GitHub',
    url: 'https://github.com/leodenglovescode',
    external: true,
    icon: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.531 1.032 1.531 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z"/></svg>`,
  },
  {
    label: 'YouTube',
    url: 'https://www.youtube.com/@leodavicode',
    external: true,
    icon: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M23.498 6.186a3.016 3.016 0 0 0-2.122-2.136C19.505 3.545 12 3.545 12 3.545s-7.505 0-9.377.505A3.017 3.017 0 0 0 .502 6.186C0 8.07 0 12 0 12s0 3.93.502 5.814a3.016 3.016 0 0 0 2.122 2.136c1.871.505 9.376.505 9.376.505s7.505 0 9.377-.505a3.015 3.015 0 0 0 2.122-2.136C24 15.93 24 12 24 12s0-3.93-.502-5.814zM9.545 15.568V8.432L15.818 12l-6.273 3.568z"/></svg>`,
  },
  {
    label: 'X',
    url: 'https://x.com/@Leodeng14',
    external: true,
    icon: `<svg viewBox="0 0 24 24" fill="currentColor"><path d="M18.244 2.25h3.308l-7.227 8.26 8.502 11.24H16.17l-4.714-6.231-5.401 6.231H2.746l7.73-8.835L1.254 2.25H8.08l4.713 6.231zm-1.161 17.52h1.833L7.084 4.126H5.117z"/></svg>`,
  },
]
</script>

<template>
  <Navbar v-if="chrome" />
  <main :class="chrome && 'max-w-3xl mx-auto px-6'">
    <RouterView v-slot="{ Component }">
      <Transition name="fade" mode="out-in">
        <component :is="Component" />
      </Transition>
    </RouterView>
  </main>
  <footer v-if="chrome" class="max-w-3xl mx-auto px-6 py-8 border-t border-fg/5 flex flex-wrap items-center justify-between gap-4">
    <p class="text-xs text-muted/90 font-mono">
      2026 © Leo Deng
    </p>
    <div class="flex flex-wrap items-center gap-x-5 gap-y-2">
      <!-- Deliberately footer-only: side pages worth finding, not worth a nav slot. -->
      <RouterLink :to="localePath('/now')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('now') }}</RouterLink>
      <RouterLink :to="localePath('/shelf')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('shelf') }}</RouterLink>
      <RouterLink :to="localePath('/stats')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('stats') }}</RouterLink>
      <RouterLink :to="localePath('/homelab')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('homelab') }}</RouterLink>
      <RouterLink :to="localePath('/daily')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('daily') }}</RouterLink>
      <RouterLink :to="localePath('/ai')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('ai') }}</RouterLink>
      <RouterLink :to="localePath('/tokens')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('tokens') }}</RouterLink>
      <RouterLink v-if="GPS_CLOCK_ENABLED" :to="localePath('/time')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('time') }}</RouterLink>
      <RouterLink :to="localePath('/terminal')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('terminal') }}</RouterLink>
      <RouterLink :to="localePath('/changelog')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('changelog') }}</RouterLink>
      <RouterLink :to="localePath('/interests')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('interests') }}</RouterLink>
      <RouterLink :to="localePath('/pgp')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">PGP</RouterLink>
      <RouterLink :to="localePath('/donations')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('donations') }}</RouterLink>
      <RouterLink :to="localePath('/privacy')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('privacy') }}</RouterLink>
      <RouterLink :to="localePath('/api-docs')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('apiDocs') }}</RouterLink>
      <RouterLink :to="localePath('/space')" class="text-xs font-mono text-muted/90 hover:text-fg transition-colors">{{ t('space') }}</RouterLink>
      <div class="flex items-center gap-4">
        <template v-for="link in socialLinks" :key="link.label">
          <RouterLink
            v-if="!link.external"
            :to="localePath(link.url)"
            :aria-label="link.label"
            class="text-muted/90 hover:text-accent transition-colors"
          >
            <span class="w-4 h-4 block" v-html="link.icon" />
          </RouterLink>
          <a
            v-else
            :href="link.url"
            target="_blank"
            rel="noopener noreferrer"
            :aria-label="link.label"
            class="text-muted/90 hover:text-accent transition-colors"
          >
            <span class="w-4 h-4 block" v-html="link.icon" />
          </a>
        </template>
      </div>
    </div>
    <CommandPalette />
    <VisitorConnection />
    <div class="w-full">
      <a :href="simpleSiteUrl" class="classic-web-button" :title="t('classicSiteTitle')">
        <strong>WEB 1.0</strong><span>{{ t('takeMeBack') }}</span>
      </a>
    </div>
  </footer>
</template>

<style scoped>
.classic-web-button {
  display: inline-block;
  width: 88px;
  padding: 3px;
  border: 2px outset #c9d5e4;
  background: #dce5f0;
  color: #183d6b;
  text-align: center;
  text-decoration: none;
  font: bold 9px/1.3 'Courier New', monospace;
}
.classic-web-button strong { display: block; background: #31537e; color: #fff; font-size: 11px; }
.classic-web-button:hover { background: #fff4b9; }
.classic-web-button:active { border-style: inset; }
.classic-web-button:focus-visible { outline: 2px solid var(--color-accent); outline-offset: 4px; }
</style>
