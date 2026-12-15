import { shallowRef } from 'vue'
import snapshot from '../content/cds.json'

export let initialCdCollection = snapshot
export const cdCollection = shallowRef(initialCdCollection)

if (import.meta.hot) {
  import.meta.hot.accept('../content/cds.json', module => {
    if (module) cdCollection.value = initialCdCollection = module.default
  })
}
