<template>
  <!-- About the console, as Frappe apps' About dialogs: the app and its version, then the details -->
  <Dialog
    :open="open"
    :title="__('About Crema')"
    size="md"
    @update:open="(value) => emit('update:open', value)"
  >
    <div class="flex flex-col gap-5">
      <div class="flex items-center gap-3">
        <span
          class="flex size-11 shrink-0 items-center justify-center rounded-lg bg-surface-gray-9"
        >
          <img :src="LOGO" alt="" class="size-6 invert dark:invert-0" />
        </span>
        <div class="flex min-w-0 flex-col gap-0.5">
          <span class="text-lg font-semibold text-ink-gray-9">{{
            __("Crema")
          }}</span>
          <span class="text-p-sm text-ink-gray-6">{{
            __("Version {0}", [version])
          }}</span>
        </div>
      </div>
      <p class="text-p-sm text-ink-gray-7">
        {{
          __(
            "Crema exposes this site to AI clients over MCP, as the signed-in user, with that user's permissions.",
          )
        }}
      </p>
      <dl
        class="flex flex-col divide-y divide-outline-gray-1 rounded-lg border border-outline-gray-2"
      >
        <div
          v-for="row in rows"
          :key="row.label"
          class="flex items-center justify-between gap-4 px-3 py-2.5 text-base"
        >
          <dt class="shrink-0 text-ink-gray-5">{{ row.label }}</dt>
          <dd
            class="min-w-0 truncate text-end text-ink-gray-8"
            :class="row.mono ? 'font-mono text-sm' : ''"
            :title="row.value"
          >
            {{ row.value || "—" }}
          </dd>
        </div>
      </dl>
    </div>
  </Dialog>
</template>

<script setup>
import { computed, watch } from "vue";
import { Dialog } from "frappe-ui";
import { __, boot } from "../../boot";
import { getVersions } from "../../api/session";
import { useLoader } from "../../composables/useLoader";

const props = defineProps({ open: { type: Boolean, default: false } });
const emit = defineEmits(["update:open"]);

// Served by Frappe from crema/public, outside this build.
const LOGO = "/assets/crema/logo.svg";

const versions = useLoader(getVersions, { immediate: false });
const version = computed(() => versions.data.value?.crema?.version || "—");

const rows = computed(() => [
  { label: __("Site"), value: boot.site_name },
  { label: __("Signed in as"), value: boot.user.full_name || boot.user.name },
  { label: __("MCP endpoint"), value: boot.mcp_url, mono: true },
]);

watch(
  () => props.open,
  (open) => {
    if (open && !versions.data.value) {
      versions.load();
    }
  },
);
</script>
