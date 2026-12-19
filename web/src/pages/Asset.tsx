import { Menu } from "@base-ui/react/menu";
import { Tabs } from "@base-ui/react/tabs";
import { CaretDownIcon, DownloadSimpleIcon, ExportIcon, PlusIcon, TrashIcon } from "@phosphor-icons/react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { type ReactNode, useState } from "react";

import { ApiError, type Asset, post, type Version } from "../api";
import { bytes, dateTime, list, sentence } from "../lib/format";
import { asset as assetQuery, refresh, useMe } from "../live";
import { Bones, Button, Confirm, Failure, Heading, HealthMark, Notice } from "../ui/kit";
import { complain, tell } from "../ui/toast";
import { CopiesPanel } from "./asset/Copies";
import { EnvironmentPanel } from "./asset/Environment";
import { HistoryPanel } from "./asset/History";
import { PreviewPanel } from "./asset/Preview";
import { SharingPanel } from "./asset/Sharing";
import { VersionsPanel } from "./asset/Versions";
import { Upload } from "./Upload";

export function AssetPage() {
  const { id } = useParams({ from: "/shell/asset/$id" });
  const { data, error, refetch } = useQuery(assetQuery(id));
  if (error) {
    return (
      <div className="page">
        <Heading title={error instanceof ApiError && error.status === 404 ? "This asset is not here" : "Asset"} />
        <Failure error={error} retry={() => void refetch()} />
        <Link to="/">Go to the vault</Link>
      </div>
    );
  }
  if (!data) {
    return (
      <div className="page">
        <Bones lines={8} />
      </div>
    );
  }
  return data.withdrawn_at ? <Withdrawn asset={data} at={data.withdrawn_at} /> : <Kept key={id} asset={data} />;
}

function Kept({ asset }: { asset: Asset }) {
  const { version: chosen, tab = "copies" } = useSearch({ from: "/shell/asset/$id" });
  const navigate = useNavigate({ from: "/asset/$id" });
  const person = useMe();
  const [adding, setAdding] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const latest = asset.versions[0]!;
  const version = asset.versions.find((item) => item.number === chosen) ?? latest;
  const base = `/api/assets/${asset.id}`;
  const mine = asset.can_manage && person.role !== "reader";

  const withdraw = useMutation({
    mutationFn: () => post<{ recorded: boolean }>(`/assets/${asset.id}/withdraw`),
    onSuccess: ({ recorded }) => {
      setWithdrawing(false);
      refresh("assets");
      tell(
        "Withdrawn",
        recorded
          ? "Nobody can open it any more. The nodes delete their copies now, or when they are back."
          : "Too few nodes are up to back up this decision. If the catalogue were lost now, the asset could return.",
      );
    },
    onError: complain,
  });

  const panels: { id: string; label: string; content: ReactNode }[] = [
    {
      id: "copies",
      label: asset.policy.k > 1 ? "Pieces" : "Copies",
      content: <CopiesPanel key={version.number} asset={asset} version={version} />,
    },
    {
      id: "preview",
      label: "Preview",
      content: <PreviewPanel key={version.number} asset={asset} version={version} />,
    },
    { id: "history", label: "History", content: <HistoryPanel id={asset.id} /> },
    { id: "versions", label: "Versions", content: <VersionsPanel asset={asset} shown={version.number} /> },
  ];
  if (version.environment) {
    const content = <EnvironmentPanel key={version.number} asset={asset} version={version} />;
    panels.push({ id: "environment", label: "Environment", content });
  }
  if (mine) panels.push({ id: "sharing", label: "Sharing", content: <SharingPanel asset={asset} /> });

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Link to="/" className="back">
            Vault
          </Link>
          <Heading title={asset.title} />
          {asset.description && <p>{asset.description}</p>}
          <HealthMark health={version.health} />
        </div>
        <div className="actions">
          <a className="button primary" href={`${base}/versions/${version.number}/content`} download>
            <DownloadSimpleIcon size={18} aria-hidden />
            Download
          </a>
          <ExportMenu base={base} version={version} />
          {mine && (
            <>
              <Button onClick={() => setAdding(true)}>
                <PlusIcon size={18} aria-hidden />
                New version
              </Button>
              <Button look="plain" onClick={() => setWithdrawing(true)}>
                <TrashIcon size={18} aria-hidden />
                Withdraw
              </Button>
            </>
          )}
        </div>
      </div>

      {version !== latest && (
        <Notice>
          You are looking at version {version.number}.{" "}
          <Link from="/asset/$id" to="." search={(old) => ({ ...old, version: undefined })}>
            Go to the current version
          </Link>
        </Notice>
      )}

      <div className="split">
        <Tabs.Root
          value={panels.some((panel) => panel.id === tab) ? tab : "copies"}
          onValueChange={(next: string) =>
            void navigate({ search: (old) => ({ ...old, tab: next === "copies" ? undefined : next }), replace: true })
          }
        >
          <Tabs.List className="tabs">
            {panels.map((panel) => (
              <Tabs.Tab key={panel.id} value={panel.id} className="tab">
                {panel.label}
              </Tabs.Tab>
            ))}
          </Tabs.List>
          {panels.map((panel) => (
            <Tabs.Panel key={panel.id} value={panel.id} className="tab-panel">
              {panel.content}
            </Tabs.Panel>
          ))}
        </Tabs.Root>
        <Facts asset={asset} version={version} />
      </div>

      <Upload open={adding} onOpenChange={setAdding} asset={asset} />
      <Confirm
        open={withdrawing}
        onOpenChange={setWithdrawing}
        title="Withdraw this asset?"
        action="Withdraw and delete"
        busy={withdraw.isPending}
        onConfirm={() => withdraw.mutate()}
      >
        <p>
          {asset.versions.length > 1 ? `All ${asset.versions.length} versions` : "The content"} of {asset.title} will
          be deleted from the nodes. This cannot be undone.
        </p>
        <p>The ledger keeps a record that an asset existed and was withdrawn, without its name.</p>
      </Confirm>
    </div>
  );
}

function ExportMenu({ base, version }: { base: string; version: Version }) {
  const here = `${base}/versions/${version.number}`;
  const files = [
    { href: `${base}/capsule`, name: "Capsule", hint: "Every version, with proof that can be checked offline" },
    { href: `${here}/manifest`, name: "Preservation manifest", hint: "The exact record the ledger refers to" },
  ];
  if (version.environment) files.push({ href: `${here}/sbom`, name: "List of components", hint: "CycloneDX" });
  return (
    <Menu.Root>
      <Menu.Trigger className="button">
        <ExportIcon size={18} aria-hidden />
        Export
        <CaretDownIcon size={14} aria-hidden />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner sideOffset={6} align="end">
          <Menu.Popup className="popup">
            <Menu.LinkItem className="item" href={`${base}/report`} target="_blank" rel="noreferrer" closeOnClick>
              <span>
                Report
                <span className="quiet small block">A page to read or print, in a new tab</span>
              </span>
            </Menu.LinkItem>
            {files.map((file) => (
              <Menu.LinkItem key={file.name} className="item" href={file.href} download closeOnClick>
                <span>
                  {file.name}
                  <span className="quiet small block">{file.hint}</span>
                </span>
              </Menu.LinkItem>
            ))}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Facts({ asset, version }: { asset: Asset; version: Version }) {
  const { format } = version;
  return (
    <aside aria-label="About this version">
      <dl className="facts">
        <Fact name="File">
          {version.filename}, {bytes(version.size)}
        </Fact>
        {format && (
          <Fact name="Format">
            {format.name} {format.version}
            {format.puid && <span className="quiet"> ({format.puid})</span>}
          </Fact>
        )}
        {format?.risk && (
          <Fact name="Risk of the format becoming unreadable">
            <span className={`risk ${format.risk.level}`}>{sentence(format.risk.level)}</span>
            {format.risk.plan !== "Retain" && <span className="block">Advice: {format.risk.plan}</span>}
            <span className="quiet small block">{format.risk.source}</span>
          </Fact>
        )}
        <Fact name="Stored as">
          {asset.policy.label}. Survives losing any {asset.policy.tolerates} nodes.
        </Fact>
        <Fact name="Preserved">
          {dateTime(version.created_at)} by {version.created_by}
        </Fact>
        {version.source && <Fact name="Came from">{version.source}</Fact>}
        {version.note && <Fact name="What changed">{version.note}</Fact>}
        {version.related.length > 0 && (
          <Fact name="Related">
            {version.related.map((link) => (
              <Link key={link.asset} to="/asset/$id" params={{ id: link.asset }} className="block">
                {link.relation || link.asset}
              </Link>
            ))}
          </Fact>
        )}
        <Fact name="SHA-256 of the file">
          <span className="mono">{version.sha256}</span>
        </Fact>
        <Fact name="Compared with the sender's fingerprint">
          {version.checksum_supplied ? "Yes, on arrival" : "No, none was sent"}
        </Fact>
        <Fact name="Asset ID">
          <span className="mono">{asset.id}</span>
        </Fact>
      </dl>
    </aside>
  );
}

function Withdrawn({ asset, at }: { asset: Asset; at: string }) {
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <Link to="/" className="back">
            Vault
          </Link>
          <Heading title="Withdrawn asset" />
          <p>The content was deleted on {dateTime(at)}. What remains is the record that it was here.</p>
        </div>
      </div>
      {asset.deletions_waiting_on.length > 0 && (
        <Notice tone="warn">
          {list(asset.deletions_waiting_on)} could not be reached. The deletion will be carried out there as soon as
          it answers.
        </Notice>
      )}
      <h2>History</h2>
      <HistoryPanel id={asset.id} />
    </div>
  );
}
