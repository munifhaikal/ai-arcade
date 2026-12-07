import { apiFetch, playerError } from './useApi'

interface KitchenDish {
  recipe: { title: string; ingredients: string[]; steps: string[] }
  nutrition: { calories_per_serving: number; tip: string; allergens_noted: string[] }
  verdict: { score: number; comment: string; improvement: string }
}

export interface KitchenAttempt extends Omit<KitchenDish, 'verdict'> {
  attempt: number
  allergy_clashes: string[]
  verdict: KitchenDish['verdict'] | null
}

export interface KitchenOrder {
  id: string
  status: 'draft' | 'queued' | 'cooking' | 'redo' | 'served' | 'refused' | 'failed'
  stage?: 'draft' | 'queued' | 'inspecting' | 'cooking' | 'reviewing' | 'redo' | 'judging' | 'served' | 'refused' | 'failed'
  attempt: number
  max_attempts: number
  redos: number
  progress: string[]
  rounds?: KitchenAttempt[]
  usable: string[]
  rejected: string[]
  served: KitchenDish | null
  reason: string
  error: { code: string; message: string } | null
}

export function useKitchen() {
  const order = ref<KitchenOrder | null>(null)
  const busy = ref(false)
  const error = ref('')
  let cancelled = false

  onBeforeUnmount(() => {
    cancelled = true
  })

  async function startCook(ingredients: string[], allergies: string[], servings: number) {
    busy.value = true
    error.value = ''
    cancelled = false
    let action = 'start a kitchen order'
    try {
      const draft = await apiFetch<KitchenOrder>('/api/games/kitchen/orders', {
        method: 'POST',
        body: JSON.stringify({}),
      })
      order.value = draft

      action = 'send your basket to the kitchen'
      const queued = await apiFetch<KitchenOrder>(`/api/games/kitchen/orders/${draft.id}/cook`, {
        method: 'POST',
        body: JSON.stringify({ ingredients, allergies, servings }),
      })
      order.value = queued

      action = 'check your kitchen order'
      for (let i = 0; i < 90; i++) {
        if (cancelled) return
        if (['served', 'refused', 'failed'].includes(order.value.status)) {
          return
        }
        await new Promise((r) => setTimeout(r, 1200))
        if (cancelled) return
        order.value = await apiFetch<KitchenOrder>(`/api/games/kitchen/orders/${draft.id}`)
      }
      if (!['served', 'refused', 'failed'].includes(order.value.status)) {
        error.value = 'The kitchen is still working on your order. Reload this page to check its progress.'
      }
    } catch (cause) {
      error.value = playerError(cause, action)
    } finally {
      busy.value = false
    }
  }

  async function refreshOrder(id: string) {
    error.value = ''
    try {
      order.value = await apiFetch<KitchenOrder>(`/api/games/kitchen/orders/${id}`)
    } catch (cause) {
      error.value = playerError(cause, 'load your kitchen order')
    }
  }

  return {
    order,
    busy,
    error,
    startCook,
    refreshOrder,
  }
}
