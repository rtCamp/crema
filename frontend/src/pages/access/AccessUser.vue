<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <LayoutHeader
      :crumbs="[
        {
          label: data?.full_name || userName,
          route: { name: 'access-user', params: { user: userName } },
        },
      ]"
    >
      <template #right-header>
        <Button
          v-if="can('revoke') && activeTokens > 0"
          theme="red"
          icon-left="lucide-log-out"
          :label="isMobileView ? undefined : __('Sign out of all apps')"
          @click="askRevoke(null)"
        />
      </template>
    </LayoutHeader>

    <LoadState
      :loading="loader.loading.value && !data"
      :error="data ? null : loader.error.value"
      @retry="loader.load()"
    >
      <RecordLayout
        v-if="data"
        v-model="tab"
        :tabs="tabs"
        :record-id="data.user"
      >
        <template #tab="{ tab: current }">
          <div
            v-if="current === 'access'"
            class="flex flex-col px-3 py-4 sm:px-8 sm:py-6"
          >
            <p class="pb-2 text-p-sm text-ink-gray-6">
              {{
                can("access_write")
                  ? __(
                      "Each switch adds or removes a Crema role on their user.",
                    )
                  : __("You can see their access but not change it.")
              }}
            </p>
            <div
              class="flex flex-col divide-y divide-outline-gray-1 overflow-hidden rounded-lg border border-outline-gray-2 bg-surface-cards"
            >
              <div
                v-for="role in ROLES"
                :key="role.role"
                class="flex items-start justify-between gap-4 px-4 py-3.5"
              >
                <div class="flex min-w-0 flex-col gap-0.5">
                  <span class="text-base font-medium text-ink-gray-8">{{
                    role.label
                  }}</span>
                  <span class="text-p-sm text-ink-gray-6">{{
                    role.description
                  }}</span>
                  <span v-if="hint(role)" class="text-p-xs text-ink-amber-7">{{
                    hint(role)
                  }}</span>
                </div>
                <Switch
                  :model-value="held.has(role.role)"
                  :disabled="
                    !can('access_write') ||
                    saving === role.role ||
                    (role.needsUser && !held.has('Crema User'))
                  "
                  :aria-label="role.label"
                  @update:model-value="(value) => onToggle(role, value)"
                />
              </div>
            </div>
          </div>

          <div v-else-if="current === 'apps'" class="px-3 py-4 sm:px-8 sm:py-6">
            <p
              v-if="data.connections === null"
              class="text-p-sm text-ink-gray-5"
            >
              {{ __("You can't see connections.") }}
            </p>
            <RecordTable
              v-else
              row-key="client"
              :columns="connectionColumns"
              :rows="data.connections"
              :empty-state="{
                icon: 'lucide-plug',
                title: __('No connected apps'),
                description: __(
                  'Apps appear here once they sign in to the MCP endpoint.',
                ),
              }"
            >
              <template #cell="{ column, row, item }">
                <span
                  v-if="column.key === 'app_name'"
                  class="truncate text-base text-ink-gray-8"
                  >{{ item || row.client }}</span
                >
                <span
                  v-else-if="column.key === 'last_connected'"
                  class="truncate text-p-xs text-ink-gray-6"
                  >{{ timeAgo(item) }}</span
                >
                <Button
                  v-else-if="
                    column.key === 'actions' &&
                    can('revoke') &&
                    row.active_tokens
                  "
                  theme="red"
                  :label="__('Sign out')"
                  @click.stop.prevent="askRevoke(row)"
                />
                <span
                  v-else
                  class="truncate text-base tabular-nums text-ink-gray-6"
                  >{{ display(item) }}</span
                >
              </template>
            </RecordTable>
          </div>

          <div v-else class="flex flex-col gap-6 px-3 py-4 sm:px-8 sm:py-6">
            <template v-if="data.activity">
              <div class="grid grid-cols-2 gap-3 lg:grid-cols-4">
                <KpiTile
                  :label="__('Calls, 7 days')"
                  :value="data.activity.calls_7d"
                />
                <KpiTile
                  :label="__('Denied, 7 days')"
                  :value="data.activity.denied_7d"
                  :tone="data.activity.denied_7d ? 'amber' : ''"
                />
                <KpiTile
                  :label="__('Errors, 7 days')"
                  :value="data.activity.errors_7d"
                  :tone="data.activity.errors_7d ? 'red' : ''"
                />
                <KpiTile
                  :label="__('Last used')"
                  :value="
                    data.activity.last_used
                      ? timeAgo(data.activity.last_used)
                      : null
                  "
                />
              </div>
              <div
                v-if="(data.activity.top_tools || []).length"
                class="flex flex-col gap-2.5 rounded-lg border border-outline-gray-2 bg-surface-cards p-4"
              >
                <h3 class="text-base font-medium text-ink-gray-8">
                  {{ __("Most used tools") }}
                </h3>
                <div
                  v-for="row in data.activity.top_tools"
                  :key="row.tool"
                  class="flex items-center gap-2.5 text-base"
                >
                  <span
                    class="w-44 shrink-0 truncate font-mono text-sm text-ink-gray-7"
                    >{{ row.tool }}</span
                  >
                  <span
                    class="h-2 flex-1 overflow-hidden rounded-full bg-surface-gray-2"
                  >
                    <span
                      class="block h-2 rounded-full bg-surface-blue-6"
                      :style="{ width: share(row.calls) }"
                    />
                  </span>
                  <span class="w-10 text-end tabular-nums text-ink-gray-7">{{
                    row.calls
                  }}</span>
                </div>
              </div>
            </template>
            <div v-if="can('activity')" class="flex flex-col gap-2">
              <div class="flex items-center justify-between gap-2">
                <h3 class="text-base font-medium text-ink-gray-8">
                  {{ __("Latest calls") }}
                </h3>
                <Button
                  variant="ghost"
                  :label="__('See all')"
                  :route="{
                    name: 'activity',
                    query: {
                      filters: JSON.stringify([['user', '=', userName]]),
                    },
                  }"
                />
              </div>
              <RecordTable
                :columns="callColumns"
                :rows="recent.data.value || []"
                :row-route="
                  (row) => ({
                    name: 'activity-entry',
                    params: { name: row.name },
                  })
                "
                :empty-state="{
                  icon: 'lucide-activity',
                  title: __('No calls yet'),
                  description: '',
                }"
              >
                <template #cell="{ column, row, item }">
                  <span
                    v-if="column.key === 'tool'"
                    class="truncate font-mono text-sm text-ink-gray-8"
                    >{{ item }}</span
                  >
                  <Badge
                    v-else-if="column.key === 'result'"
                    :theme="resultTheme(item)"
                    :label="resultLabel(item)"
                  />
                  <span
                    v-else-if="column.key === 'creation'"
                    class="truncate text-p-xs text-ink-gray-6"
                    >{{ formatDateTime(item) }}</span
                  >
                  <span v-else class="truncate text-base text-ink-gray-6">
                    {{
                      row.ref_doctype
                        ? `${row.ref_doctype} ${row.ref_name || ""}`
                        : "—"
                    }}
                  </span>
                </template>
              </RecordTable>
            </div>
          </div>
        </template>

        <template #summary>
          <RecordSummary
            person
            :title="data.full_name || data.user"
            :subtitle="data.user"
            :image="data.user_image || ''"
          >
            <template #actions>
              <Button
                icon-left="lucide-shield-question"
                :label="__('Check an action')"
                :route="{
                  name: 'access',
                  query: { tab: 'check', user: userName },
                }"
              />
            </template>
          </RecordSummary>
        </template>

        <template #side>
          <Section :label="__('Access')">
            <div class="flex flex-wrap gap-1">
              <Badge
                v-if="!data.enabled"
                theme="red"
                :label="__('Disabled user')"
              />
              <Badge
                v-for="chip in chips"
                :key="chip.label"
                :theme="chip.theme"
                :label="chip.label"
              />
              <Badge
                v-if="!chips.length && data.enabled"
                :label="__('No AI access')"
              />
            </div>
            <Field
              :label="__('Crema roles')"
              :value="(data.roles || []).join(', ') || null"
            />
          </Section>
          <Section :label="__('Use')">
            <Field
              :label="__('Connected apps')"
              :value="
                data.connections === null ? null : data.connections.length
              "
            />
            <Field
              :label="__('Active tokens')"
              :value="data.connections === null ? null : activeTokens"
            />
            <Field
              :label="__('Last used')"
              :value="
                data.activity?.last_used
                  ? timeAgo(data.activity.last_used)
                  : null
              "
            />
            <Field
              :label="__('Calls, 7 days')"
              :value="data.activity ? data.activity.calls_7d : null"
            />
          </Section>
        </template>
      </RecordLayout>
    </LoadState>

    <Dialog
      v-model:open="confirm.open"
      :title="confirm.title"
      :message="confirm.message"
      :icon="confirm.icon"
      theme="red"
      size="md"
      :actions="[
        {
          label: confirm.action,
          variant: 'solid',
          theme: 'red',
          onClick: confirm.run,
        },
        { label: __('Cancel'), onClick: ({ close }) => close() },
      ]"
    />
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { Avatar, Badge, Button, Dialog, Switch, toast } from "frappe-ui";
import { __, boot, can, state } from "../../boot";
import { ROLES, capabilityChips } from "./roles";
import {
  getUserAccess,
  revokeUserConnections,
  updateUserAccess,
} from "../../api/access";
import { getList, toastError } from "../../api/client";
import { useLoader } from "../../composables/useLoader";
import {
  display,
  formatDateTime,
  resultLabel,
  resultTheme,
  timeAgo,
} from "../../utils";
import KpiTile from "../../components/KpiTile.vue";
import LoadState from "../../components/LoadState.vue";
import LayoutHeader from "../../components/layout/LayoutHeader.vue";
import Field from "../../components/Field.vue";
import ListViewBuilder from "../../components/ListViewBuilder.vue";
import RecordLayout from "../../components/RecordLayout.vue";
import RecordSummary from "../../components/RecordSummary.vue";
import RecordTable from "../../components/RecordTable.vue";
import Section from "../../components/Section.vue";
import { useScreenSize } from "../../composables/useScreenSize";

const { isMobileView } = useScreenSize();
const tab = ref("access");
const tabs = [
  {
    label: __("What they can do"),
    value: "access",
    icon: "lucide-shield-check",
  },
  { label: __("Connected apps"), value: "apps", icon: "lucide-plug" },
  { label: __("Recent activity"), value: "activity", icon: "lucide-activity" },
];
const connectionColumns = [
  { label: __("App"), key: "app_name", width: "18rem", mobile: true },
  { label: __("Active tokens"), key: "active_tokens", width: "8rem" },
  { label: __("Last connected"), key: "last_connected", width: "10rem" },
  { label: "", key: "actions", width: "7rem", align: "right", mobile: true },
];
const callColumns = [
  { label: __("Tool"), key: "tool", width: "14rem", mobile: true },
  { label: __("Record"), key: "record", width: "minmax(10rem, 1fr)" },
  { label: __("Result"), key: "result", width: "7rem", mobile: true },
  { label: __("When"), key: "creation", width: "9rem" },
];
const route = useRoute();
const userName = computed(() => route.params.user);

const loader = useLoader(() => getUserAccess(userName.value), {
  immediate: false,
});
const recent = useLoader(
  () =>
    can("activity")
      ? getList("Crema Action Log", {
          fields: [
            "name",
            "creation",
            "tool",
            "result",
            "ref_doctype",
            "ref_name",
          ],
          filters: [["user", "=", userName.value]],
          orderBy: "creation desc",
          pageLength: 10,
        })
      : Promise.resolve([]),
  { immediate: false, initial: [] },
);

watch(
  userName,
  () => {
    loader.data.value = null;
    loader.load();
    recent.load();
  },
  { immediate: true },
);

const data = computed(() =>
  loader.data.value?.user === userName.value ? loader.data.value : null,
);

const held = computed(() => new Set(data.value?.roles || []));
const chips = computed(() =>
  capabilityChips(data.value?.roles, {
    enabled: data.value?.enabled,
    writesPaused: state.writesPaused,
    plannerEnabled: boot.planner_enabled,
  }),
);
const activeTokens = computed(() =>
  (data.value?.connections || []).reduce(
    (total, item) => total + (item.active_tokens || 0),
    0,
  ),
);
const topMax = computed(() =>
  Math.max(
    1,
    ...(data.value?.activity?.top_tools || []).map((row) => row.calls),
  ),
);

function share(count) {
  return `${Math.max(2, (count / topMax.value) * 100)}%`;
}

function hint(role) {
  if (role.needsUser && !held.value.has("Crema User")) {
    return __("Needs “Can connect” first.");
  }
  if (
    role.role === "Crema Write User" &&
    held.value.has(role.role) &&
    state.writesPaused
  ) {
    return __("Writes are paused for everyone right now.");
  }
  if (
    role.role === "Crema Planner" &&
    held.value.has(role.role) &&
    !boot.planner_enabled
  ) {
    return __("The planner is switched off in Settings.");
  }
  return "";
}

// Roles
const saving = ref("");

function onToggle(role, enabled) {
  if (role.role === "Crema User" && !enabled) {
    openConfirm({
      title: __("Remove AI access?"),
      message: __(
        "{0} can no longer connect any AI client. Their other Crema roles stay but do nothing.",
        [data.value.full_name || data.value.user],
      ),
      icon: "lucide-user-x",
      action: __("Remove access"),
      run: async ({ close }) => {
        await setRole(role, false);
        close();
      },
    });
    return;
  }
  setRole(role, enabled);
}

async function setRole(role, enabled) {
  saving.value = role.role;
  try {
    await updateUserAccess(userName.value, role.role, enabled);
    toast.success(
      enabled ? __("{0}: on", [role.label]) : __("{0}: off", [role.label]),
    );
    await loader.load();
  } catch (error) {
    toastError(error, __("Could not change access"));
  } finally {
    saving.value = "";
  }
}

// Signing out of apps
const confirm = reactive({
  open: false,
  title: "",
  message: "",
  icon: "",
  action: "",
  run: () => {},
});

function openConfirm(options) {
  Object.assign(confirm, options, { open: true });
}

function askRevoke(connection) {
  const who = data.value.full_name || data.value.user;
  openConfirm({
    title: connection
      ? __("Sign out of {0}?", [connection.app_name || connection.client])
      : __("Sign out of all apps?"),
    message: connection
      ? __("{0} has to sign in to {1} again. Their access stays as it is.", [
          who,
          connection.app_name || connection.client,
        ])
      : __(
          "{0} is signed out of every connected AI client. Their access stays as it is.",
          [who],
        ),
    icon: "lucide-log-out",
    action: __("Sign out"),
    run: async ({ close }) => {
      try {
        const response = await revokeUserConnections(
          userName.value,
          connection?.client,
        );
        const count = response?.revoked ?? 0;
        toast.success(
          count === 1
            ? __("Revoked 1 connection")
            : __("Revoked {0} connections", [count]),
        );
        close();
        loader.load();
      } catch (error) {
        toastError(error, __("Could not sign them out"));
      }
    },
  });
}
</script>
