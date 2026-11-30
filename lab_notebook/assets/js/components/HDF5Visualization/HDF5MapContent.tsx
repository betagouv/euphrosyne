import { Suspense } from "react";
import {
  assertArrayShape,
  assertDataset,
  assertNumericType,
  useDataContext,
  useEntity,
  useSuspenseQueries,
} from "@h5web/app";

import { HDF5DatasetEntry } from "../../hdf5";
import HDF5DataLoadingIndicator from "../HDF5DataLoadingIndicator";
import HDF5MetadataPanel from "../HDF5MetadataPanel";
import { HDF5MapVisualization } from "./HDF5MapVisualization";
import { buildMapMetadataRows } from "./metadata";
import {
  mapPanelStyle,
  metadataPanelStyle,
  visualizationLayoutStyle,
  visualizationLoadingStyle,
} from "./styles";

export function HDF5MapContent({ entry }: { entry: HDF5DatasetEntry }) {
  const t = {
    loadingMapVisualization: window.gettext("Loading map visualization..."),
  };

  if (entry.dataKind !== "map") {
    throw new Error("Expected selected HDF5 entry to be a map.");
  }

  const dataset = useEntity(entry.datasetPath);
  assertDataset(dataset, "Expected selected HDF5 entry to be a dataset.");
  assertArrayShape(dataset, "Expected selected HDF5 entry to be an array.");
  assertNumericType(dataset, "Expected selected HDF5 entry to be numeric.");

  if (dataset.shape.dims.length !== 3) {
    throw new Error(
      "Expected selected HDF5 map entry to be a three-dimensional array.",
    );
  }

  const { queries } = useDataContext();
  const acquisition = useEntity(entry.acquisitionPath || "/");
  const detector = useEntity(entry.groupPath);
  const [
    { data: acquisitionAttrs },
    { data: detectorAttrs },
    { data: datasetAttrs },
  ] = useSuspenseQueries({
    queries: [
      queries.attrValues(acquisition),
      queries.attrValues(detector),
      queries.attrValues(dataset),
    ],
  });
  const metadataRows = buildMapMetadataRows(entry, {
    ...acquisitionAttrs,
    ...detectorAttrs,
    ...datasetAttrs,
  });

  return (
    <div css={visualizationLayoutStyle}>
      <aside css={metadataPanelStyle}>
        <HDF5MetadataPanel rows={metadataRows} />
      </aside>
      <Suspense
        fallback={
          <div css={[mapPanelStyle, visualizationLoadingStyle]}>
            <HDF5DataLoadingIndicator
              datasetPath={entry.datasetPath}
              filePath={entry.filePath}
              label={t.loadingMapVisualization}
            />
          </div>
        }
      >
        <HDF5MapVisualization
          dataset={dataset}
          entryId={entry.id}
          metadataRows={metadataRows}
        />
      </Suspense>
    </div>
  );
}
