// app-shell (Bugalug toolkit): the common look and layout.
//
//   import "@toolkits/app-shell/theme.css";   // first, then the app's own styles
//   import { AppShell, Home, Dock } from "@toolkits/app-shell";

export { AppShell, type ShellProps } from "./AppShell";
export { Dock, type Pane } from "./Dock";
export { Docked } from "./Docked";
export { Home, type HomeItem, type HomeProps } from "./Home";
export { Tabs, type TabItem } from "./Tabs";
export { Nav, type Place } from "./Nav";
export { RailNav, type RailItem, type RailNavProps } from "./RailNav";
export { SideColumn, type SideColumnProps } from "./SideColumn";
export { amount, leftWords, unitOf, UNITS, UNIT_SUFFIX, NO_RESET_LINE, type Unit, type LineWindow } from "./units";
export { SettingsPage, SettingsSection, WhoBadge, Meter, KeepsCard, sizeWords, resetWords, NO_RESET, type Who, type SettingsSectionProps, type MeterProps, type MeterWindow, type KeepsRow } from "./Settings";
