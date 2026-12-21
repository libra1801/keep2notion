#!/usr/bin/python
# -*- coding: UTF-8 -*-
import json
import os
from dotenv import load_dotenv
import pendulum
from notion_helper import NotionHelper
import requests
import utils
from config import workout_properties_type_dict
import re
import time

LOGIN_API = "https://api.gotokeep.com/v1.1/users/login"
DATA_API = "https://api.gotokeep.com/pd/v3/stats/detail?dateUnit=all&type=all&lastDate={last_date}"
LOG_API = "https://api.gotokeep.com/pd/v3/{type}log/{id}"
WEIGHT = "https://api.gotokeep.com/feynman/v3/data-center/sub/body-data/detail?indicatorType=WEIGHT&pageSize=10"

keep_headers = {
    "User-Agent": "Mozilla/5.0 (X11; Ubuntu; Linux x86_64; rv:78.0) Gecko/20100101 Firefox/78.0",
    "Content-Type": "application/x-www-form-urlencoded;charset=utf-8",
}
load_dotenv()


def get_equipment():
    categories = ["shoe","intelligent_wear","sport_facilities","bicycle"]
    results = []
    for category in categories:
        response = requests.get(
            f"https://api.gotokeep.com/equipment-webapp/enableBind/my/all/list?firstCategory={category}", headers=keep_headers)
        if response.ok:
            data = response.json().get("data")
            if data:
                itemList = data.get("itemList")
                if itemList:
                    results.extend(itemList)
        else:
            print("请求失败:", response.text)
    return results


def login():
    countryCode = os.getenv("COUNTRY_CODE","86")
    mobile = os.getenv("KEEP_MOBILE")
    password = os.getenv("KEEP_PASSWORD")
    data = {"mobile": mobile, "password": password,"countryCode":countryCode}
    r = requests.post(LOGIN_API, headers=keep_headers, data=data)
    if r.ok:
        print("登录成功")
        token = r.json()["data"]["token"]
        return token
    else:
        print(r.text)
        return None


def get_enable_bind_equipment(logId,equipment_dict):
    url = f"https://api.gotokeep.com/equipment-webapp/equipmentType/first/category/enableBind/listAll?logId={logId}"
    response = requests.get(url, headers=keep_headers)
    if response.ok:
        data = response.json().get("data", [])
        results = []
        for item in data:
            first_category = item.get("type")
            category_response = requests.get(
                f"https://api.gotokeep.com/equipment-webapp/enableBind/my/all/list?logId={logId}&firstCategory={first_category}",
                headers=keep_headers
            )
            if category_response.ok:
                items = category_response.json().get("data", {}).get("itemList", [])
                # 过滤掉bindStatus为false的item，并且只返回itemId
                filtered_items = [equipment_dict[item.get("itemId")] for item in items if item.get("bindStatus") and item.get("itemId") in equipment_dict]
                results.extend(filtered_items)
            else:
                print(f"请求失败: {category_response.text}")
        with open("enable_bind_equipment.json", "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=4)
        return results
    else:
        print("请求失败:", response.text)
        return None

def get_weight_data():
    results = []
    next_page_token = None
    while True:
        url = WEIGHT
        if next_page_token:
            url += f"&nextPageToken={next_page_token}"
        response = requests.get(url, headers=keep_headers)
        if response.ok:
            data = response.json().get("data", {})
            results.extend(data.get("list", []))
            if not data.get("hasNextPage"):
                break
            next_page_token = data.get("nextPageToken")
        else:
            print("获取数据失败:", response.text)
            break
    return results

def insert_weight_data_to_notion(weight_data):
    # 获取 Notion 数据库中的所有数据
    existing_ids = set()
    notion_weights = notion_helper.query_all(
        datasource_id=notion_helper.weight_datasource_id)
    for item in notion_weights:
        if item.get("properties").get("id"):
            existing_ids.add(item.get("properties").get(
                "id").get("rich_text")[0].get("plain_text"))

    # 遍历数据并插入到 Notion
    for entry in weight_data:
        entry_id = entry.get("id")
        if entry_id in existing_ids:
            continue  # 跳过已存在的数据
        # 准备 Notion 数据库属性
        properties = {
            "id": {"rich_text": [{"text": {"content": entry_id}}]},
            "时间": {"date": {"start": pendulum.from_timestamp(entry["time"]["sampleEndTime"] / 1000, tz='Asia/Shanghai').to_iso8601_string()}},
            "重量": {"number": entry["value"]},
            "来源": {"title": [{"text": {"content": entry["source"]["displayName"]}}]},
            "单位": {"rich_text": [{"text": {"content": entry["indicatorUnit"]}}]},
        }
        icon_url = entry["source"].get("iconUrl")
        if icon_url:
            icon = utils.get_icon(icon_url)
            # 插入数据到 Notion
            notion_helper.client.pages.create(
                parent={"database_id": notion_helper.weight_database_id},
                properties=properties,
                cover=icon, icon=icon
            )
        else:
            notion_helper.client.pages.create(
                parent={"database_id": notion_helper.weight_database_id},
                properties=properties
            )

equipment_dict = {
    "intelligent_wear":"智能穿戴",
    "shoe":"运动鞋",
    "intelligent_hardware":"运动器械",
    "bicycle":"自行车",
}

def insert_equipment_to_notion(equipments, database_id, datasource_id):
    # 获取 Notion 数据库中的所有数据
    existing_ids = dict()
    notion_shoes = notion_helper.query_all(
        datasource_id=datasource_id)
    for item in notion_shoes:
        if item.get("properties").get("id"):
            page_id = item.get("id")
            rich_text = item.get("properties").get("id").get("rich_text")
            if rich_text:
                id = rich_text[0].get("plain_text")
                existing_ids[id] = page_id
    # 遍历数据并插入到 Notion
    for entry in equipments:
        entry_id = entry.get("itemId")
        if entry_id in existing_ids:
            continue  # 跳过已存在的数据
        # 准备 Notion 数据库属性
        properties = {
            "id": {"rich_text": [{"text": {"content": entry_id}}]},
            "Name": {"title": [{"text": {"content": entry["name"]}}]},
            "类型": {"select": {"name":equipment_dict.get(entry["equipmentType"])}},
            "描述": {"rich_text": [{"text": {"content": entry["desc"]}}]},
            "关联记录": {"rich_text": [{"text": {"content": entry["bindDesc"]}}]},
        }
        icon_url = entry["image"]
        if icon_url:
            icon = utils.get_icon(icon_url)
            # 插入数据到 Notion
            result = notion_helper.client.pages.create(
                parent={"database_id": database_id},
                properties=properties,
                cover=icon, icon=icon
            )
        else:
            result = notion_helper.client.pages.create(
                parent={"database_id": database_id},
                properties=properties
            )
        if result:
            existing_ids[result.get("id")] = entry_id
    return existing_ids

def get_date_from_str(last_datetime, date_str):
    pattern = '(\d+)月(\d+)日'
    numbers = re.findall(pattern, date_str)
    month = int(numbers[0][0], 10)
    day = int(numbers[0][1], 10)
    date = pendulum.datetime(last_datetime.year, month, day, tz='Asia/Shanghai')
    if( date > last_datetime ):
        date = date.add(years=-1)
    #print(date)
    return date.format('YYYY-MM-DD')

def get_run_id():
    last_date = 0
    stats = []
    steps = {}
    last_datetime = pendulum.today()
    while 1:
        print(f"last date = {last_datetime}")
        r = requests.get(DATA_API.format(
            last_date=last_date), headers=keep_headers)
        if not r.ok:
            print(f"请求失败: {r.text}")
            break
        data = r.json().get("data") or {}
        for record in data.get("records") or []:
            for log in record.get("logs") or []:
                if log.get("type") == "stats":
                    stats.append(log.get("stats"))
                if log.get("type") == "steps":
                    steps[get_date_from_str(last_datetime, record.get("date"))] = log.get("steps").get("steps")
        next_date = data.get("lastTimestamp")
        # 游标为空或不再前进时结束，避免死循环
        if not next_date or next_date == last_date:
            break
        last_date = next_date
        last_datetime = pendulum.from_timestamp(last_date / 1000, tz='Asia/Shanghai')
        # 全量翻页，放慢请求避免触发风控
        time.sleep(0.5)
    return stats, steps

# 只处理「近一个月内为空」或「近3天」的记录：既补空缺，又能刷新当天及最近几天的步数
_STEPS_DATE_PROP = os.getenv("STEPS_DATE_PROPERTY", "时间")
_STEPS_NUMBER_PROP = os.getenv("STEPS_NUMBER_PROPERTY", "Steps")
_RECENT_DATE = pendulum.today(tz="Asia/Shanghai").subtract(days=2).format("YYYY-MM-DD")
STEPS_FILTER = {
    "or": [
        {
            "and": [
                {"property": _STEPS_DATE_PROP, "date": {"past_month": {}}},
                {"property": _STEPS_NUMBER_PROP, "number": {"is_empty": True}},
            ]
        },
        {"property": _STEPS_DATE_PROP, "date": {"on_or_after": _RECENT_DATE}},
    ]
}


def get_weight_datasource_id():
    """优先使用显式配置的库 ID，方便库改名或父页面结构变化时直接指向目标库"""
    explicit = os.getenv("WEIGHT_DATABASE_ID")
    if explicit:
        db = notion_helper.client.databases.retrieve(database_id=explicit)
        sources = db.get("data_sources") or []
        if not sources:
            raise Exception(f"数据库 {explicit} 没有可用的 data_source")
        return sources[0].get("id")
    if not notion_helper.weight_datasource_id:
        raise Exception("未找到体重库，请配置 WEIGHT_DATABASE_NAME 或 WEIGHT_DATABASE_ID")
    return notion_helper.weight_datasource_id


def update_steps_data_to_notion(steps_data):
    date_prop = _STEPS_DATE_PROP
    number_prop = _STEPS_NUMBER_PROP
    datasource_id = get_weight_datasource_id()
    print(f"目标库={os.getenv('WEIGHT_DATABASE_ID') or notion_helper.database_name_dict.get('WEIGHT_DATABASE_NAME')} "
          f"日期属性={date_prop} 步数属性={number_prop}", flush=True)
    if STEPS_FILTER:
        notion_steps = notion_helper.query_all_by_book(
            datasource_id=datasource_id, filter=STEPS_FILTER)
    else:
        notion_steps = notion_helper.query_all(
            datasource_id=datasource_id)
    pages = []
    prop_names = set()
    for item in notion_steps:
        props = item.get("properties") or {}
        prop_names.update(props.keys())
        content = (props.get(date_prop) or {}).get("date") or {}
        # 时间可能带时分和时区，只取日期部分与步数的 YYYY-MM-DD 对齐
        if content.get("start"):
            pages.append({"id": item.get("id"), "date": content.get("start")[:10]})
    print(f"待更新页面 {len(pages)} 条，步数数据 {len(steps_data)} 天")
    if not pages:
        print(f"该库属性: {sorted(prop_names)[:20]}")
        print(f"父页面下的子库: {sorted(notion_helper.database_id_dict.keys())}")
        print("可用 WEIGHT_DATABASE_NAME / STEPS_DATE_PROPERTY / STEPS_NUMBER_PROPERTY 调整目标")
        return
    matched = 0
    for page in pages:
        if page.get("date") in steps_data:
            notion_helper.client.pages.update(
                page_id=page.get("id"),
                properties={number_prop: {"number": steps_data[page.get("date")]}}
            )
            matched += 1
    print(f"实际写入 {matched} 条步数")
    
def get_lastest():
    s = set()
    notion_workouts = notion_helper.query_all(
        datasource_id=notion_helper.workout_datasource_id
    )
    for i in notion_workouts:
        if i.get("properties").get("Id"):
            rich_text = i.get("properties").get("Id").get("rich_text")
            if rich_text:
                s.add(rich_text[0].get("plain_text"))
    return s


def get_run_data(log,equipment_dict):
    r = requests.get(
        LOG_API.format(type=log.get("type"), id=log.get("id")), headers=keep_headers
    )
    if r.ok:
        print(r.json())
        data = r.json().get("data")
        workout = {}
        end_time = pendulum.from_timestamp(
            data.get("endTime") / 1000, tz="Asia/Shanghai"
        )
        workout["标题"] = log.get("name")
        workout["Id"] = data.get("id")
        workout["开始时间"] = data.get("startTime") / 1000
        workout["结束时间"] = data.get("endTime") / 1000
        workout["距离"] = round(data.get("distance", 0))
        workout["运动时长"] = data.get("duration")
        workout["平均配速"] = data.get("averagePace")
        workout["消耗热量"] = data.get("calorie")
        workout["运动类型"] = [
            notion_helper.get_relation_id(
                log.get("name"), id=notion_helper.type_database_id, datasource_id=notion_helper.type_datasource_id, icon=log.get("icon"))
        ]
        type_name = None
        if (log.get("type") == "running"):
            type_name = "跑步"
        elif (log.get("type") == "hiking"):
            type_name = "步行"
        elif (log.get("type") == "cycling"):
            type_name = "骑行"
        if type_name:
            workout["运动类型"].append(notion_helper.get_relation_id(
                type_name, id=notion_helper.type_database_id, datasource_id=notion_helper.type_datasource_id, icon=log.get("icon")))
        heartRate = data.get("heartRate")
        if heartRate:
            workout["平均心率"] = heartRate.get("averageHeartRate")
            workout["最大心率"] = heartRate.get("maxHeartRate")
        end_time = pendulum.from_timestamp(
            data.get("endTime") / 1000, tz="Asia/Shanghai"
        )
        cover = data.get("shareImg")
        if cover is None:
            cover = log.get("trackWaterMark")
        equipment = get_enable_bind_equipment(log.get("id"),equipment_dict)
        if equipment:
            workout["我的装备"] = equipment
        add_to_notion(workout, end_time, log.get("icon"), cover)


def add_to_notion(workout, end_time, icon, cover):
    properties = utils.get_properties(workout, workout_properties_type_dict)
    notion_helper.get_date_relation(properties, end_time)
    parent = {
        "database_id": notion_helper.workout_database_id,
        "type": "database_id",
    }
    icon = utils.get_icon(icon) if icon else {"type":"emoji","emoji": "🏃"}
    # 封面长图有限制
    if cover and len(cover) <= 2000:
        pass
    else:
        if cover:
            cover = utils.upload_cover(cover)
        else:
            cover = "https://images.unsplash.com/photo-1547483238-f400e65ccd56?q=80&w=2970&auto=format&fit=crop&ixlib=rb-4.0.3&ixid=M3wxMjA3fDB8MHxwaG90by1wYWdlfHx8fGVufDB8fHx8fA%3D%3D"
    notion_helper.create_page(
        parent=parent, properties=properties, cover=utils.get_icon(cover), icon=icon
    )
try:
    notion_helper = NotionHelper()
except Exception as e:
    print(f"Notion 初始化失败: {type(e).__name__}: {e}", flush=True)
    print(f"NOTION_PAGE={'已配置' if os.getenv('NOTION_PAGE') else '缺失'}", flush=True)
    raise

def main():
    # 仅同步步数时跳过运动、体重、装备，避免与 NotionHub 重复写入
    steps_only = os.getenv("STEPS_ONLY") == "true"
    token = login()
    if not token:
        raise Exception("Keep 登录失败，请检查 KEEP_MOBILE / KEEP_PASSWORD / COUNTRY_CODE")
    keep_headers["Authorization"] = f"Bearer {token}"
    if not steps_only:
        s = get_lastest()
        weight_data = get_weight_data()
        if weight_data:
            insert_weight_data_to_notion(weight_data)
        equipments = get_equipment()
        equipment_dict= {}
        if equipments:
            equipment_dict = insert_equipment_to_notion(equipments,notion_helper.equipment_database_id, notion_helper.equipment_datasource_id)
    logs, steps = get_run_id()
    #print(steps)
    update_steps_data_to_notion(steps)
    if not steps_only and logs:
        # 按照结束时间倒序排序
        logs = sorted(logs, key=lambda x: x["endTime"])
        for log in logs:
            id = log.get("id")
            if id in s:
                continue
            # 去掉重复数据
            if log.get("isDoubtful"):
                continue
            get_run_data(log,equipment_dict)

if __name__ == "__main__":
    main()
