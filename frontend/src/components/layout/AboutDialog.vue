<template>
  <Dialog
    :open="open"
    :title="__('About Crema')"
    size="md"
    @update:open="(value) => emit('update:open', value)"
  >
    <div class="flex flex-col gap-4">
      <p class="text-p-sm text-ink-gray-7">
        {{
          __(
            "Crema exposes this site to AI clients over MCP, as the signed-in user, with that user's permissions.",
          )
        }}
      </p>
      <div class="grid grid-cols-2 gap-4">
        <Field :label="__('App')" :value="__('Crema')" />
        <Field :label="__('Version')" :value="version" />
        <Field :label="__('Site')" :value="boot.site_name" />
        <Field
          :label="__('Signed in as')"
          :value="boot.user.full_name || boot.user.name"
        />
      </div>
      <Field :label="__('MCP endpoint')" :value="boot.mcp_url" mono />
    </div>
  </Dialog>
</template>

<script setup>
import { computed, watch } from "vue";
import { Dialog } from "frappe-ui";
import { __, boot } from "../../boot";
import { getVersions } from "../../api/session";
import { useLoader } from "../../composables/useLoader";
import Field from "../Field.vue";

const props = defineProps({ open: { type: Boolean, default: false } });
const emit = defineEmits(["update:open"]);

const versions = useLoader(getVersions, { immediate: false });
const version = computed(() => versions.data.value?.crema?.version || "—");

watch(
  () => props.open,
  (open) => {
    if (open && !versions.data.value) {
      versions.load();
    }
  },
);
</script>
