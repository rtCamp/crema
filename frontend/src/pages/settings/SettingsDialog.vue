<template>
  <!--
    Settings in a dialog: the tabs on a grey column on the left, the open tab on the right with its title and the
    Save button at the top, and only that pane scrolling. Every tab edits the one Crema Settings
    record, so one Save keeps the changes made on any of them.
  -->
  <Dialog v-model:open="open" size="5xl" bare>
    <div class="flex h-[calc(100vh-8rem)] overflow-hidden">
      <nav
        class="hidden w-56 shrink-0 flex-col overflow-y-auto bg-surface-sidebar py-1 ps-1 sm:flex"
        :aria-label="__('Settings')"
      >
        <h1
          class="my-[3px] ms-1 flex h-7.5 items-center px-2 text-xs font-medium text-ink-gray-5"
        >
          {{ __("Settings") }}
        </h1>
        <div class="space-y-[3px] pe-2 ps-1">
          <button
            v-for="item in TABS"
            :key="item.key"
            type="button"
            class="flex h-7 w-full items-center gap-2 rounded px-2 text-start"
            :class="
              item.key === tab
                ? 'bg-surface-elevation-3 shadow-sm'
                : 'hover:bg-surface-gray-2'
            "
            :aria-current="item.key === tab ? 'page' : undefined"
            @click="tab = item.key"
          >
            <span
              :class="item.icon"
              class="size-4 shrink-0 text-ink-gray-7"
              aria-hidden="true"
            />
            <span class="truncate text-p-sm text-ink-gray-8">{{
              item.label
            }}</span>
          </button>
        </div>
      </nav>

      <div
        class="flex min-w-0 flex-1 flex-col overflow-hidden bg-surface-elevation-2"
      >
        <div
          class="flex shrink-0 items-start justify-between gap-4 px-4 pb-6 pt-6 sm:px-10 sm:pt-8"
        >
          <div class="flex min-w-0 flex-col gap-1">
            <!-- On a phone the rail is hidden: the tabs are a select here instead. -->
            <select
              v-if="isMobileView"
              v-model="tab"
              class="mb-2 rounded border-outline-gray-2 bg-surface-gray-2 text-base"
              :aria-label="__('Settings')"
            >
              <option v-for="item in TABS" :key="item.key" :value="item.key">
                {{ item.label }}
              </option>
            </select>
            <h2 class="text-lg font-semibold text-ink-gray-8">
              {{ current.label }}
            </h2>
            <p class="max-w-md text-p-sm text-ink-gray-6">
              {{ current.description }}
            </p>
          </div>
          <div class="flex shrink-0 items-center gap-2">
            <Badge v-if="dirty" theme="orange" :label="__('Not saved')" />
            <Button
              v-if="editable && dirty"
              :label="__('Discard')"
              :disabled="saving"
              @click="reset"
            />
            <Button
              v-if="editable"
              variant="solid"
              :label="__('Save')"
              :loading="saving"
              :disabled="!dirty"
              @click="save"
            />
            <Button
              variant="ghost"
              icon="lucide-x"
              :aria-label="__('Close')"
              @click="open = false"
            />
          </div>
        </div>

        <div class="min-h-0 flex-1 overflow-y-auto px-4 pb-8 sm:px-10">
          <LoadState
            :loading="loader.loading.value && !form"
            :error="form ? null : loader.error.value"
            @retry="loader.load()"
          >
            <template v-if="form">
              <div
                v-if="!editable"
                class="mb-2 flex items-start gap-2 rounded-lg bg-surface-gray-2 px-3.5 py-2.5 text-p-sm text-ink-gray-7"
              >
                <span
                  class="lucide-lock mt-0.5 size-4 shrink-0"
                  aria-hidden="true"
                />
                <span>{{
                  __("You can see these settings but not change them.")
                }}</span>
              </div>

              <!-- Each setting a row, what it does on the left and its
                   control on the right; groups apart, under their headings. -->
              <template v-if="current.groups">
                <section
                  v-for="(group, index) in current.groups"
                  :key="group.key"
                  :class="
                    index ? 'mt-8 border-t border-outline-gray-1 pt-8' : ''
                  "
                >
                  <h3
                    v-if="current.groups.length > 1"
                    class="text-base font-semibold text-ink-gray-9"
                  >
                    {{ group.title }}
                  </h3>
                  <div
                    class="flex flex-col divide-y divide-outline-gray-1"
                    :class="current.groups.length > 1 ? 'mt-2' : ''"
                  >
                    <div
                      v-for="field in shownFields(group)"
                      :key="field.name"
                      class="flex items-center justify-between gap-6 py-3.5"
                    >
                      <label
                        :for="`setting-${field.name}`"
                        class="flex min-w-0 flex-col gap-1"
                      >
                        <span class="text-base font-medium text-ink-gray-8">{{
                          field.label
                        }}</span>
                        <span class="text-p-sm text-ink-gray-6">{{
                          field.help
                        }}</span>
                      </label>
                      <Switch
                        v-if="field.type === 'check'"
                        :id="`setting-${field.name}`"
                        :model-value="Boolean(form[field.name])"
                        :disabled="!editable"
                        @update:model-value="
                          (value) => (form[field.name] = value ? 1 : 0)
                        "
                      />
                      <TextInput
                        v-else
                        :id="`setting-${field.name}`"
                        class="w-28 shrink-0 [&_input]:text-end [&_input]:tabular-nums"
                        type="number"
                        min="0"
                        :model-value="form[field.name]"
                        :disabled="!editable"
                        @update:model-value="
                          (value) => (form[field.name] = toInt(value))
                        "
                      />
                    </div>
                  </div>
                </section>
              </template>

              <FormSection v-else-if="tab === 'data'" :columns="1">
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
                <HiddenFields
                  v-model="form.hidden_fields"
                  :disabled="!editable"
                />
              </FormSection>

              <FormSection v-else :columns="1">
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
      </div>
    </div>
  </Dialog>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import {
  Badge,
  Button,
  Dialog,
  FormControl,
  Switch,
  TextInput,
  toast,
} from "frappe-ui";
import { __, boot, can, state } from "../../boot";
import { getDoc, setValues, toastError } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import { useScreenSize } from "../../composables/useScreenSize";
import { copyText } from "../../utils";
import { DOCTYPE_LISTS, GROUPS } from "./fields";
import FormSection from "../../components/FormSection.vue";
import LoadState from "../../components/LoadState.vue";
import MultiLinkPicker from "../../components/MultiLinkPicker.vue";
import HiddenFields from "./HiddenFields.vue";
import OAuthClients from "./OAuthClients.vue";

const DOCTYPE = "Crema Settings";
const group = (key) => GROUPS.find((item) => item.key === key);

const TABS = [
  {
    key: "general",
    label: __("General"),
    icon: "lucide-settings-2",
    description: __("How AI clients change data, and how long approvals last."),
    groups: [group("writes")],
  },
  {
    key: "limits",
    label: __("Limits"),
    icon: "lucide-gauge",
    description: __("What one read, list or client registration may cost."),
    groups: [group("queries"), group("registration")],
  },
  {
    key: "planner",
    label: __("Planner"),
    icon: "lucide-clipboard-list",
    description: group("planner").description,
    groups: [group("planner")],
  },
  {
    key: "data",
    label: __("Data access"),
    icon: "lucide-shield-half",
    description: __(
      "DocTypes and fields kept from the AI. The user's own permissions decide the rest, so keep these lists short.",
    ),
  },
  {
    key: "connecting",
    label: __("Connecting"),
    icon: "lucide-plug",
    description: __(
      "The address AI clients connect to, and the clients that have registered.",
    ),
  },
];

const editable = computed(() => can("settings_write"));
const { isMobileView } = useScreenSize();
const SCALARS = GROUPS.flatMap((item) =>
  item.fields.map((field) => field.name),
);
const LISTS = DOCTYPE_LISTS.map((list) => list.name);

const tab = computed({
  get: () =>
    TABS.some((item) => item.key === state.settings.tab)
      ? state.settings.tab
      : TABS[0].key,
  set: (value) => (state.settings.tab = value),
});
const current = computed(() => TABS.find((item) => item.key === tab.value));

const loader = useLoader(() => getDoc(DOCTYPE, DOCTYPE), { immediate: false });
const form = ref(null);
const saving = ref(false);

/** Open or closed; closing with unsaved changes asks first, and drops them. */
const open = computed({
  get: () => state.settings.open,
  set: (value) => {
    if (
      !value &&
      dirty.value &&
      !window.confirm(__("Close without saving your changes?"))
    ) {
      return;
    }
    if (!value) {
      reset();
    }
    state.settings.open = value;
  },
});

// Loaded each time it opens, so it shows what another admin may have saved since.
watch(
  () => state.settings.open,
  (value) => {
    if (value) {
      loader.load();
    }
  },
  { immediate: true },
);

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

/** The group's fields but those whose switch (dependsOn) is off. */
function shownFields(group) {
  return group.fields.filter(
    (field) => !field.dependsOn || form.value[field.dependsOn],
  );
}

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
</script>
