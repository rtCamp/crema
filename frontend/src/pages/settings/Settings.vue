<template>
  <LayoutHeader>
    <template #right-header>
      <Badge v-if="dirty" theme="orange" :label="__('Not saved')" />
    </template>
  </LayoutHeader>
  <div
    class="flex w-full max-w-4xl flex-col px-3 pt-2 sm:px-5"
    :class="editable ? 'pb-24' : 'pb-10'"
  >
    <LoadState
      :loading="loader.loading.value && !form"
      :error="form ? null : loader.error.value"
      @retry="loader.load()"
    >
      <template v-if="form">
        <div
          v-if="!editable"
          class="mt-3 flex items-start gap-2 rounded-lg bg-surface-gray-2 px-3.5 py-2.5 text-p-sm text-ink-gray-7"
        >
          <span class="lucide-lock mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>{{
            __("You can see these settings but not change them.")
          }}</span>
        </div>

        <FormSection
          v-for="group in GROUPS"
          :key="group.title"
          :title="group.title"
          :description="group.description"
        >
          <template v-for="field in group.fields" :key="field.name">
            <div v-if="field.type === 'check'" class="sm:col-span-2">
              <Switch
                :model-value="Boolean(form[field.name])"
                :label="field.label"
                :description="field.help"
                :disabled="!editable"
                @update:model-value="
                  (value) => (form[field.name] = value ? 1 : 0)
                "
              />
            </div>
            <FormControl
              v-else
              type="number"
              :model-value="form[field.name]"
              :label="field.label"
              :description="field.help"
              :disabled="!editable"
              min="0"
              @update:model-value="(value) => (form[field.name] = toInt(value))"
            />
          </template>
        </FormSection>

        <FormSection
          :title="__('DocTypes kept from the AI')"
          :description="
            __(
              'The user\'s own permissions decide the rest, so keep these lists short.',
            )
          "
          :columns="1"
        >
          <MultiLinkPicker
            v-for="list in DOCTYPE_LISTS"
            :key="list.name"
            v-model="form[list.name]"
            doctype="DocType"
            :label="list.label"
            :description="list.help"
            :placeholder="__('Add DocTypes')"
            :empty-text="__('None')"
            :disabled="!editable"
          />
          <HiddenFields v-model="form.hidden_fields" :disabled="!editable" />
        </FormSection>

        <FormSection :title="__('Connecting')" :columns="1">
          <div class="flex flex-wrap items-end gap-2">
            <FormControl
              class="min-w-0 flex-1"
              :model-value="boot.mcp_url"
              :label="__('MCP endpoint')"
              disabled
            />
            <Button
              icon-left="lucide-copy"
              :label="__('Copy')"
              @click="copyUrl"
            />
          </div>
          <OAuthClients />
        </FormSection>
      </template>
    </LoadState>
  </div>

  <div
    v-if="form && editable"
    class="sticky bottom-0 z-10 flex flex-wrap items-center justify-end gap-2 border-t border-outline-gray-1 bg-surface-base px-3 py-3 sm:px-5"
  >
    <span v-if="dirty" class="mr-auto text-p-sm text-ink-gray-6">{{
      __("You have unsaved changes.")
    }}</span>
    <Button
      :label="__('Discard')"
      :disabled="!dirty || saving"
      @click="reset"
    />
    <Button
      variant="solid"
      :label="__('Save')"
      :loading="saving"
      :disabled="!dirty"
      @click="save"
    />
  </div>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { onBeforeRouteLeave } from "vue-router";
import { Badge, Button, FormControl, Switch, toast } from "frappe-ui";
import { __, boot, can, state } from "../../boot";
import { getDoc, setValues, toastError } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import { copyText } from "../../utils";
import { DOCTYPE_LISTS, GROUPS } from "./fields";
import FormSection from "../../components/FormSection.vue";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import LoadState from "../../components/LoadState.vue";
import MultiLinkPicker from "../../components/MultiLinkPicker.vue";
import HiddenFields from "./HiddenFields.vue";
import OAuthClients from "./OAuthClients.vue";

const DOCTYPE = "Crema Settings";
const editable = computed(() => can("settings_write"));
const SCALARS = GROUPS.flatMap((group) =>
  group.fields.map((field) => field.name),
);
const LISTS = DOCTYPE_LISTS.map((list) => list.name);

const loader = useLoader(() => getDoc(DOCTYPE, DOCTYPE));
const form = ref(null);
const saving = ref(false);

/** The edited fields, with the DocType lists as plain names. */
function pick(doc) {
  const values = {};
  for (const name of SCALARS) {
    values[name] = doc[name] ?? 0;
  }
  for (const name of LISTS) {
    values[name] = (doc[name] || []).map((row) => row.document_type);
  }
  values.hidden_fields = (doc.hidden_fields || []).map((row) => ({
    document_type: row.document_type,
    fieldname: row.fieldname,
  }));
  return values;
}

const original = computed(() =>
  loader.data.value ? pick(loader.data.value) : null,
);

function reset() {
  form.value = original.value
    ? JSON.parse(JSON.stringify(original.value))
    : null;
}

watch(original, (value) => {
  reset();
  if (value) {
    state.writesPaused = Boolean(value.pause_writes);
  }
});

const dirty = computed(
  () =>
    Boolean(form.value && original.value) &&
    JSON.stringify(form.value) !== JSON.stringify(original.value),
);

function toInt(value) {
  const number = parseInt(value, 10);
  return Number.isNaN(number) ? 0 : number;
}

/** Only what changed, with the DocType lists back as child rows. */
function changedValues() {
  const values = {};
  for (const name of [...SCALARS, ...LISTS, "hidden_fields"]) {
    if (
      JSON.stringify(form.value[name]) !== JSON.stringify(original.value[name])
    ) {
      values[name] = LISTS.includes(name)
        ? form.value[name].map((document_type) => ({ document_type }))
        : form.value[name];
    }
  }
  return values;
}

async function save() {
  saving.value = true;
  try {
    loader.data.value = await setValues(DOCTYPE, DOCTYPE, changedValues());
    toast.success(__("Settings saved"));
  } catch (error) {
    toastError(error, __("Could not save the settings"));
  } finally {
    saving.value = false;
  }
}

async function copyUrl() {
  if (await copyText(boot.mcp_url)) {
    toast.success(__("Copied"));
  } else {
    toast.error(__("Could not copy. The MCP URL is {0}", [boot.mcp_url]));
  }
}

onBeforeRouteLeave(
  () =>
    !dirty.value || window.confirm(__("Leave without saving your changes?")),
);
</script>
