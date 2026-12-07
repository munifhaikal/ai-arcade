<script setup lang="ts">
useHead({ title: 'Settings' })

const { user, changeUsername, changePassword, signOutEverywhere, deleteAccount } = useAuth()
const router = useRouter()

const newUsername = ref('')
const usernameCurrentPw = ref('')
const pwCurrent = ref('')
const pwNew = ref('')
const pwAgain = ref('')
const deletePw = ref('')
const feedback = ref('')
const error = ref('')
const busy = ref(false)

async function handleUsername() {
  busy.value = true
  error.value = ''
  feedback.value = ''
  try {
    await changeUsername(usernameCurrentPw.value, newUsername.value)
    feedback.value = 'Username updated.'
    newUsername.value = ''
    usernameCurrentPw.value = ''
  } catch (cause) {
    error.value = playerError(cause, 'update your username')
  } finally {
    busy.value = false
  }
}

async function handlePassword() {
  busy.value = true
  error.value = ''
  feedback.value = ''
  try {
    await changePassword(pwCurrent.value, pwNew.value, pwAgain.value)
    await router.push('/login')
  } catch (cause) {
    error.value = playerError(cause, 'change your password')
  } finally {
    busy.value = false
  }
}

async function handleSignOutAll() {
  busy.value = true
  error.value = ''
  try {
    await signOutEverywhere()
    await router.push('/login')
  } catch (cause) {
    error.value = playerError(cause, 'sign out of all devices')
  } finally {
    busy.value = false
  }
}

async function handleDelete() {
  busy.value = true
  error.value = ''
  try {
    await deleteAccount(deletePw.value)
    await router.push('/login')
  } catch (cause) {
    error.value = playerError(cause, 'delete your account')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="settings-page">
    <div class="row" style="justify-content: space-between; margin-bottom: 1rem">
      <h1 style="margin: 0">Settings</h1>
      <NuxtLink to="/?view=games" class="btn btn-secondary btn-sm">Back to games</NuxtLink>
    </div>

    <nav class="row settings-section-links" aria-label="Settings sections">
      <a href="#user-information" class="btn btn-secondary btn-sm">User information</a>
      <a href="#game-settings" class="btn btn-secondary btn-sm">Game settings</a>
    </nav>

    <section id="user-information" class="settings-section" aria-labelledby="user-info-heading">
      <h2 id="user-info-heading">User information</h2>
      <dl v-if="user" class="card settings-profile">
        <div><dt>Username</dt><dd>{{ user.username }}</dd></div>
        <div><dt>Game ID</dt><dd>{{ user.game_id }}</dd></div>
        <div><dt>Email</dt><dd>{{ user.email }}</dd></div>
      </dl>

      <div v-if="error" class="alert alert-error" role="alert">{{ error }}</div>
      <div v-if="feedback" class="alert alert-success" role="status">{{ feedback }}</div>

      <details class="card settings-disclosure">
        <summary>Change username</summary>
        <form @submit.prevent="handleUsername">
          <div class="field">
            <label for="new-username">New username</label>
            <input id="new-username" v-model="newUsername" type="text" class="input" required />
          </div>
          <div class="field">
            <label for="user-cur-pw">Current password</label>
            <input id="user-cur-pw" v-model="usernameCurrentPw" type="password" class="input" required />
          </div>
          <button type="submit" class="btn" :disabled="busy">Save username</button>
        </form>
      </details>

      <details class="card settings-disclosure">
        <summary>Change password</summary>
        <form @submit.prevent="handlePassword">
          <div class="field">
            <label for="pw-cur">Current password</label>
            <input id="pw-cur" v-model="pwCurrent" type="password" class="input" required />
          </div>
          <div class="field">
            <label for="pw-new">New password (10–256 chars)</label>
            <input id="pw-new" v-model="pwNew" type="password" class="input" required />
          </div>
          <div class="field">
            <label for="pw-again">Confirm new password</label>
            <input id="pw-again" v-model="pwAgain" type="password" class="input" required />
          </div>
          <button type="submit" class="btn" :disabled="busy">Update password</button>
        </form>
      </details>

      <details class="card settings-disclosure">
        <summary>Manage signed-in devices</summary>
        <p class="muted">Sign out of AI Arcade in every browser and on every device.</p>
        <button type="button" class="btn btn-secondary" :disabled="busy" @click="handleSignOutAll">
          Sign out everywhere
        </button>
      </details>

      <details class="card settings-disclosure">
        <summary>Delete account</summary>
        <p class="muted">Permanently removes your account and removes you from all leaderboards.</p>
        <form @submit.prevent="handleDelete">
          <div class="field">
            <label for="del-pw">Current password</label>
            <input id="del-pw" v-model="deletePw" type="password" class="input" required />
          </div>
          <button type="submit" class="btn btn-danger" :disabled="busy">Delete my account</button>
        </form>
      </details>
    </section>

    <section id="game-settings" class="settings-section" aria-labelledby="game-settings-heading">
      <h2 id="game-settings-heading">Game settings</h2>
      <ArcadeAudioSettings />
      <ModelProviderSettings />
    </section>
  </div>
</template>

<style scoped>
.settings-page { max-inline-size: 45rem; margin-inline: auto; padding-block-end: 2rem; }
.settings-section-links { margin-block-end: 1.4rem; }
.settings-section { display: grid; gap: 0.65rem; margin-block-end: 1.5rem; scroll-margin-block-start: 1rem; }
.settings-section h2, .settings-profile { margin: 0; }
.settings-profile { display: grid; gap: 0.6rem; }
.settings-profile dt { font-weight: 700; }
.settings-profile dd { margin: 0; overflow-wrap: anywhere; }
.settings-disclosure summary { cursor: pointer; font-weight: 700; }
.settings-disclosure summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 0.25rem; }
.settings-disclosure form { margin-block-start: 0.85rem; }
</style>
