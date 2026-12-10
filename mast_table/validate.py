import json
import logging
import os
import warnings
from astroquery.exceptions import MaxResultsWarning


# locations for metadata from MissionMAST:
missions = ['jwst', 'roman', 'hst']
unique_column_path = os.path.join(os.path.dirname(__file__), 'data/unique_columns_per_mission.json')

list_products = []


def _get_list_products_fields():
    from astroquery.mast import MastMissions

    mast = MastMissions()

    if len(list_products) > 0:
        return list_products

    for mission in missions:
        logging.info(f"Searching for list_products fields for {mission=}")
        mast.mission = mission

        with warnings.catch_warnings():
            warnings.simplefilter('ignore', MaxResultsWarning)
            obs = mast.query_criteria(limit=1)

        products = mast.get_product_list(obs)
        list_products.extend([dict(
            name=name,
            data_type=products[name].dtype,
            description=""  # TODO: extract column metadata description when available via DAAPI
        ) for name in products.colnames])

    return list_products


def get_mast_unique_columns(update=True):
    """
    Return a dictionary of columns in observation query
    results from astroqery.mast.missions.MastMissions
    that are unique to each mission.

    To update the cached columns, run:

        from mast_table import validate
        validate.get_mast_unique_columns(update=True)
    """
    from astroquery.mast import MastMissions

    mast = MastMissions()

    columns_available = dict()
    unique_columns = dict()

    for mission in missions:
        mast.mission = mission
        logging.info(f"Searching for observation fields for {mission=}")
        column_list = mast.get_column_list()
        column_names = column_list['name'].tolist()
        columns_available[mission] = set(sorted(column_names))

    list_products = _get_list_products_fields()
    columns_available['list_products'] = set(sorted(col['name'] for col in list_products))
    compare_to_missions = missions + ['list_products']

    for mission in compare_to_missions:
        other_missions = list(compare_to_missions)
        other_missions.remove(mission)

        other_mission_columns = set()
        for other_mission in other_missions:
            other_mission_columns |= columns_available[other_mission]

        unique_columns[mission] = list(
            columns_available[mission].difference(
                other_mission_columns
            )
        )

    if update:
        with open(unique_column_path, 'w') as json_file:
            json.dump(
                unique_columns,
                json_file,
                indent=4,
                sort_keys=True
            )

    return unique_columns


def detect_mission_or_products(table):
    """
    Detect which mission was queried by the results from an astroquery.mast.missions
    query by looking for unique columns in the `astropy.table.Table`.
    """
    unique_columns = json.load(open(unique_column_path, 'r'))
    columns = table.colnames

    for mission in missions + ['list_products']:
        if any(name in unique_columns[mission] for name in columns):
            return mission


def get_column_descriptions(mission, table):
    if mission == "list_products":
        list_products = _get_list_products_fields()
        return list_products

    column_descriptions = [
        {
            "name": col,
            "description": table[col].meta.get("description")
        }
        for col in table.colnames
    ]

    return column_descriptions
