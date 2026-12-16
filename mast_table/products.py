import json
import os
import numpy as np
import warnings
from astroquery.mast import MastMissions

import astropy.units as u
from astropy.coordinates import Angle, SkyCoord
from astropy.table import Table
from astropy.wcs import WCS, FITSFixedWarning

import roman_datamodels as rdm

# Dictionary mapping file suffix to compatible file extensions
# and the corresponding jdaviz format for JWST and Roman products.
# For other missions, see:
# https://outerspace.stsci.edu/spaces/MASTDATA/pages/94963707/MAST+Data+Product+Types
product_suffix_extension_map = {
    # JWST + Roman Level 2 calibrated images
    '_cal': dict(extensions=['fits', 'asdf'], format='Image'),

    # Roman Level 3 mosaic images
    '_coadd': dict(extensions=['asdf'], format='Image'),

    # JWST Level 3 combined images
    '_i2d': dict(extensions=['fits'], format='Image'),

    # JWST + Roman uncalibrated ramp cubes
    '_uncal': dict(extensions=['fits', 'asdf'], format='Ramp'),

    # JWST + Roman source catalogs
    '_cat': dict(extensions=['parquet', 'ecsv'], format='Source Catalog')
}

load_supported_file_extensions = [
    'fits', 'asdf', 'ecsv', 'parquet'
]


class Product:
    """
    Query result row for one MAST data product.
    """
    def __init__(self, product):
        self.product = dict(product)
        self.suffix = product['file_suffix']
        self.filename = product['filename']
        self.file_extension = os.path.splitext(self.filename)[-1][1:]

        self.supported_extension = self.file_extension in load_supported_file_extensions

        if not self.supported_extension:
            return

        self.jdaviz = None
        self.mast_aladin = None

        if self.filename.startswith('jw'):
            self.mission = 'jwst'
        elif self.filename.startswith('r'):
            self.mission = 'roman'
        else:
            self.mission = 'hst'

        self.missions = MastMissions(mission=self.mission)
        self.product_stream = None

        if self.suffix in product_suffix_extension_map:
            accepted_products = product_suffix_extension_map[self.suffix]
            if self.file_extension in accepted_products['extensions']:
                self.format = product_suffix_extension_map[self.suffix]['format']

                if self.mission == 'jwst' and self.file_extension == 'ecsv':
                    # MastMissions.get_product does not suport JWST _cat files
                    # as of Dec 2026, so get the data download URL and open
                    # the file directly:
                    url = self.missions._get_download_url(product['uri'])
                    self.product_stream = Table.read(url)

                elif self.mission == 'roman' and self.file_extension == 'asdf':
                    with self.missions.get_product(product['uri']) as asdf_file:
                        self.product_stream = rdm.open(asdf_file)

                        # download the data extension:
                        self.product_stream.data[:]

                else:
                    self.product_stream = self.missions.get_product(product['uri'])

        if self.product_stream is None:

            accepted_product_types = json.dumps(
                product_suffix_extension_map,
                indent=2,
                sort_keys=True
            )

            raise ValueError(
                f"Data product {self.filename} does not match one of the supported product types "
                f"for export to another app. Must be one of:\n{accepted_product_types}"
            )

    def load_into(self, jdaviz=None, mast_aladin=None, pan_zoom=True):
        """
        Load `Product.product_stream` into jdaviz or mast-aladin. At least
        one of `jdaviz` or `mast_aladin` must be set to an app instance.

        Parameters
        ----------
        jdaviz : jdaviz.App
        mast_aladin : mast_aladin.MastAladin
        pan_zoom : bool
            If True, pan and zoom the viewport to focus on the
            newly loaded data product.
        """

        if jdaviz is None and mast_aladin is None:
            raise ValueError(
                "`load_into` requies at least one argument "
                "for either `jdaviz` or `mast_aladin`."
            )

        if not self.supported_extension:
            if jdaviz and not mast_aladin:
                app = 'jdaviz'
            elif mast_aladin and not jdaviz:
                app = 'mast-aladin'
            else:
                app = 'jdaviz or mast-aladin'

            warnings.warn(
                f"Data product {self.filename} can not be loaded into {app}. "
                f"Supported data product extensions are: {load_supported_file_extensions}"
            )
            return

        self.jdaviz = jdaviz
        self.mast_aladin = mast_aladin

        with warnings.catch_warnings():
            # ignore warning when FITS are "fixed"
            warnings.simplefilter('ignore', FITSFixedWarning)

            if jdaviz:

                jdaviz.load(self.product_stream, loader='object', format=self.format)

                # `pan_zoom` requires viewer to be WCS linked
                # orientation = jdaviz.plugins['Orientation']
                # orientation.align_by = 'WCS'

                # if pan_zoom:
                #     from jdaviz.configs.imviz.plugins.viewers import ImvizImageView

                #     # find the first image viewer:
                #     for _, viewer in jdaviz.viewers.items():
                #         if isinstance(viewer, ImvizImageView):
                #             break

                #         glue_image_viewer = viewer._obj.glue_viewer

                #     self.pan_zoom(glue_image_viewer)

                return

            if mast_aladin:
                if self.file_extension == 'asdf':
                    overlay = mast_aladin.add_asdf(self.product_stream)

                elif self.file_extension == 'fits':
                    # use WCS to find corner coordinates:
                    overlay = mast_aladin.add_fits(self.product_stream)

                elif self.file_extension in ['parquet', 'ecsv']:
                    if self.file_extension == 'ecsv':
                        # JWST _cat files contain mixin columns that must be parsed
                        # before they can be loaded into mast-aladin
                        _remove_mixin_columns(self.product_stream)

                    overlay = mast_aladin.add_table(self.product_stream)

                if pan_zoom:
                    self.pan_zoom(mast_aladin)

                return overlay

    def pan_zoom(self, app):
        """
        `pan_zoom` calls one of the `pan_zoom_*` methods, which are
        specific to the data format {'Image', 'Source Catalog'} and
        mission {'jwst', 'roman'}. `app` can be an instance of
        `jdaviz.App` or `mast_aladin.MastAladin`.
        """
        if self.mission == 'roman':
            if self.format == 'Image':
                self.pan_zoom_roman_image(app)

            elif self.format == 'Source Catalog':
                self.pan_zoom_roman_catalog(app)

        elif self.mission == 'jwst':
            if self.format == 'Image':
                self.pan_zoom_jwst_image(app)

            elif self.format == 'Source Catalog':
                self.pan_zoom_jwst_catalog(app)

    def pan_zoom_roman_image(self, app):
        """
        Get Roman image corners using the GWCS and bounding box
        to set the viewport center and fov.
        """
        wcs = self.product_stream.meta.wcs

        # origin coordinate of the WCS:
        n_x, n_y = wcs.pixel_shape
        center = wcs.pixel_to_world(n_x / 2, n_y / 2)

        # approximate size of fov from GWCS:
        bb_x = wcs.bounding_box.intervals[0]
        bb_y = wcs.bounding_box.intervals[1]

        pixel_corners = [
            [bb_x.lower, bb_x.upper, bb_x.upper, bb_x.lower],
            [bb_y.lower, bb_y.lower, bb_y.upper, bb_y.upper]
        ]
        world_corners = wcs.pixel_to_world(*pixel_corners)
        fov = world_corners[:, None].separation(world_corners[None, :]).max()

        app.set_viewport(
            center=center,
            fov=fov
        )

    def pan_zoom_jwst_image(self, app):
        """
        Get JWST image corners using the WCS to set the
        viewport center and fov.
        """
        wcs = WCS(self.product_stream[1].header)

        # origin coordinate of the WCS:
        ra, dec = wcs.wcs.crval
        center = SkyCoord(ra=ra, dec=dec, unit=u.deg)

        # approximate size of fov from WCS:
        n_x, n_y = wcs.pixel_shape
        pixel_corners = [
            [0, n_x, n_x, 0],
            [0, 0, n_y, n_y]
        ]
        world_corners = wcs.pixel_to_world(*pixel_corners)

        # find maximum separation between corners
        fov = world_corners[:, None].separation(world_corners[None, :]).max()

        app.set_viewport(
            center=center,
            fov=fov
        )

    def pan_zoom_roman_catalog(self, app):
        """
        Set viewport center to the midpoint between the max/min in
        RA and Dec, set viewport fov to the separation between the
        max and min RA.

        Expects 'ra' and 'dec' columns to exist in Roman catalog.
        """
        app.set_viewport(
            **_viewport_from_ra_dec(
                self.product_stream['ra'],
                self.product_stream['dec']
            )
        )

    def pan_zoom_jwst_catalog(self, app):
        """
        Set viewport center to the midpoint between the max/min in
        RA and Dec, set viewport fov to the separation between the
        max and min RA.

        Expects JWST catalog to have a 'sky_centroid' mixin column.
        """
        ra = self.product_stream['sky_centroid_ra']
        dec = self.product_stream['sky_centroid_dec']
        app.set_viewport(**_viewport_from_ra_dec(ra, dec))


def _viewport_from_ra_dec(ra, dec):
    """
    Compute viewport center as the midpoint between the max/min in
    RA and Dec, and viewport fov as the separation between the
    max and min RA.
    """
    if len(ra) == 0:
        return dict(center=None, fov=None)

    elif len(ra) > 1:
        ra_min = np.nanmin(ra)
        ra_max = np.nanmax(ra)
        dec_min = np.nanmin(dec)
        dec_max = np.nanmax(dec)

        center = SkyCoord(
            ra=0.5 * (ra_min + ra_max),
            dec=0.5 * (dec_min + dec_max),
            unit=u.deg
        )

        ra_range = abs(ra_max - ra_min) * u.deg
        wrapped_ra_range = Angle(ra_range).wrap_at(180 * u.deg)
        fov = abs(wrapped_ra_range)

    elif len(ra) == 1:
        center = SkyCoord(ra=ra[0], dec=dec[0], unit=u.deg)
        fov = 0.1 * u.deg

    return dict(center=center, fov=fov)


def _remove_mixin_columns(catalog):
    """
    Iterate over columns in a source catalog to find SkyCoord mixin
    columns and convert them into separate ra/dec columns. For a SkyCoord
    mixin column named "coord", new columns "coord_ra" and "coord_dec" will
    be created with units of degrees, and "coord" will be removed.

    JWST _cat files contain mixin columns that must be parsed
    before they can be loaded into mast-aladin.

    Parameters
    ----------
    catalog : `astropy.table.Table`
    """
    if not catalog.has_mixin_columns:
        return

    remove_columns = []
    new_columns = {}
    for name, column in catalog.columns.items():

        if isinstance(column, SkyCoord):
            new_columns[f"{name}_ra"] = column.ra.degree
            new_columns[f"{name}_dec"] = column.dec.degree
            remove_columns.append(name)

    catalog.add_columns(list(new_columns.values()), names=list(new_columns.keys()))
    catalog.remove_columns(remove_columns)
