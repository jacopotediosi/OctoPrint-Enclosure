/* global $, _, gettext, ko, OctoPrint, OCTOPRINT_VIEWMODELS, PNotify, showConfirmationDialog */

$(function () {
  // ##########
  // ### Knockout bindings
  // ##########

  /**
   * Shows a temperature saved in Celsius in the unit chosen in the settings, and saves what is typed back in Celsius.
   * With `temperatureInterval: true` the value is a difference between two temperatures, e.g. a deadband.
   */
  ko.bindingHandlers.temperature = {
    init: function (element, valueAccessor, allBindings, viewModel, bindingContext) {
      ko.utils.registerEventHandler(element, 'change', function () {
        const value = parseFloat(element.value)
        valueAccessor()(isNaN(value) ? null : bindingContext.$root.toCelsius(value, allBindings.get('temperatureInterval')))
      })
    },
    update: function (element, valueAccessor, allBindings, viewModel, bindingContext) {
      const value = parseFloat(ko.unwrap(valueAccessor()))
      element.value = isNaN(value) ? '' : bindingContext.$root.fromCelsius(value, allBindings.get('temperatureInterval'))
    }
  }

  /**
   * Shows the placeholder of a select, its first option, when the saved value is not one of its options.
   */
  ko.bindingHandlers.placeholderWhenUnset = {
    after: ['options', 'value'],
    update: function (element, valueAccessor, allBindings) {
      ko.unwrap(allBindings.get('value'))
      ko.unwrap(allBindings.get('options'))
      setTimeout(function () {
        if (element.selectedIndex === -1) {
          element.selectedIndex = 0
        }
      }, 0)
    }
  }

  /**
   * Selects several of `choices` into `selected`, with a text field that suggests the choices not selected yet.
   */
  ko.bindingHandlers.multiselect = {
    init: function (element, valueAccessor) {
      // Get selected, unselected, and all choices
      const selected = valueAccessor().selected
      const choices = valueAccessor().choices
      const unselectedChoices = function () {
        return choices.filter(function (choice) {
          return selected.indexOf(choice) < 0
        })
      }

      // Create Bootstrap's typeahead: it suggests the unselected choices that contain what is typed, and selects the one picked
      $(element).typeahead({
        source: unselectedChoices,
        items: choices.length,
        matcher: function (choice) {
          return choice.toLowerCase().indexOf(this.query.toLowerCase()) >= 0
        },
        highlighter: function (choice) {
          return this.query ? $.fn.typeahead.Constructor.prototype.highlighter.call(this, choice) : choice
        },
        updater: function (choice) {
          selected.push(choice)
          return ''
        }
      })
      const typeahead = $(element).data('typeahead')

      // Bootstrap's typeahead shows nothing for an empty field: give it every unselected choice, filtered by what is
      // typed
      $(element).on('click', function () {
        typeahead.query = element.value
        typeahead.process(unselectedChoices())
      })

      // Bootstrap's typeahead opens below the field: scroll the box that scrolls the field, if needed, so that the whole
      // menu is visible
      const show = typeahead.show
      typeahead.show = function () {
        show.call(this)
        let box = element.parentElement
        while (box && !/auto|scroll/.test(window.getComputedStyle(box).overflowY)) {
          box = box.parentElement
        }
        if (box) {
          const hiddenHeight = this.$menu[0].getBoundingClientRect().bottom - box.getBoundingClientRect().bottom
          box.scrollTop += Math.max(hiddenHeight, 0)
        }
        return this
      }

      // Close the menu when the field leaves the visible part of the page
      const observer = new window.IntersectionObserver(function (entries) {
        if (!entries[0].isIntersecting) {
          typeahead.hide()
        }
      })
      observer.observe(element)
      ko.utils.domNodeDisposal.addDisposeCallback(element, function () {
        observer.disconnect()
      })
    }
  }

  // ##########
  // ### View model
  // ##########

  function EnclosureViewModel (parameters) {
    // ##########
    // ### Const and variables
    // ##########
    const self = this

    // ### OctoPrint view models

    self.settingsViewModel = parameters[0]
    self.loginStateViewModel = parameters[1]
    self.accessViewModel = parameters[2]
    self.printerStateViewModel = parameters[3]

    // ### Settings items

    /** Inputs settings items */
    self.inputs = ko.observableArray()
    /** Outputs settings items */
    self.outputs = ko.observableArray()
    /** Actions settings items */
    self.actions = ko.observableArray()
    /** Automations settings items */
    self.automations = ko.observableArray()

    // ### Runtime states

    /** Runtime state of inputs, by id */
    self.inputStates = {}
    /** Runtime state of outputs, by id */
    self.outputStates = {}
    /** Runtime state of automations, by id */
    self.automationStates = {}

    /** Number of frontend pushes received, by kind of state */
    self.pushCounts = { inputs: 0, outputs: 0, automations: 0 }

    // ### Temperatures

    /** Temperature units by name, each with its symbol and how it converts from Celsius */
    self.temperatureUnits = {}

    // ### Settings forms

    /** Keys that the settings items of each settings list have */
    self.settingsKeys = {}

    /** The fields of the settings forms, by their path */
    self.settingsFieldsByPath = {}

    /** Types of sensor that read each kind of measurement */
    self.sensorTypesByMeasurementType = {}

    /** Settings items whose card is open */
    self.openSettingsItems = ko.observableArray()

    // ### Invalid settings

    /** The name of each settings item that is not valid */
    self.invalidSettingsItemNames = ko.observable([])

    /** The notification about the settings items that are not valid, or null if none is shown */
    self.invalidSettingsNotification = null

    // ### Sensor tests

    /** How long to wait for the outcome of a sensor test */
    const SENSOR_TEST_TIMEOUT_MS = 60 * 1000

    /** The last sensor test run */
    self.lastSensorTest = ko.observable(null)

    // ### Requirements

    /** How often to check the requirements of the settings items while the settings are open */
    const REQUIREMENTS_CHECK_INTERVAL_MS = 5 * 1000

    /** How long to wait after the settings items change before checking their requirements again */
    const REQUIREMENTS_RECHECK_DELAY_MS = 500

    /** The last check of the requirements: the body sent to the backend, and the unmet requirements the backend listed */
    self.lastRequirementsCheck = ko.observable({ body: { settings_lists: {} }, unmetRequirements: [] })

    /** The settings items with unmet requirements */
    self.settingsItemsWithUnmetRequirements = ko.observable([])

    /** Number of frontend pushes of the settings items with unmet requirements received */
    self.unmetRequirementsPushCount = 0

    /** The timer that checks the requirements while the settings are open */
    self.requirementsCheckTimer = null

    /** The subscription that checks the requirements again after the settings items change in settings tab */
    self.requirementsRecheckSubscription = null

    // ##########
    // ### Helpers
    // ##########

    self.pluginSettings = function () {
      return self.settingsViewModel.settings.plugins.enclosure
    }

    self.buildPluginUrl = function (path) {
      return OctoPrint.getBlueprintUrl('enclosure') + path
    }

    self.notify = function (text, type, options) {
      return new PNotify($.extend({
        title: 'Enclosure',
        title_escape: true,
        text,
        text_escape: true,
        type
      }, options))
    }

    self.notifyRequestError = function (response) {
      const errors = (response.responseJSON && response.responseJSON.errors) || [gettext('The request failed.')]
      self.notify(errors.join(' '), 'error')
    }

    self.isSameId = function (firstId, secondId) {
      return String(firstId) === String(secondId)
    }

    // ##########
    // ### Permissions
    // ##########

    self.hasPluginPermissionKo = function (key) {
      return ko.pureComputed(function () {
        return self.loginStateViewModel.hasPermission(self.accessViewModel.permissions['PLUGIN_ENCLOSURE_' + key])
      })
    }

    self.hasStatusPermission = self.hasPluginPermissionKo('STATUS')
    self.hasOutputsControlPermission = self.hasPluginPermissionKo('OUTPUTS_CONTROL')
    self.hasActionsRunPermission = self.hasPluginPermissionKo('ACTIONS_RUN')
    self.hasAutomationsEnablePermission = self.hasPluginPermissionKo('AUTOMATIONS_ENABLE')

    self.hasSettingsPermission = ko.pureComputed(function () {
      return self.loginStateViewModel.hasPermission(self.accessViewModel.permissions.SETTINGS)
    })

    self.canSendGcode = ko.pureComputed(function () {
      return self.hasActionsRunPermission() && self.printerStateViewModel.isOperational()
    })

    // ##########
    // ### Temperatures
    // ##########

    self.temperatureUnit = ko.pureComputed(function () {
      return self.temperatureUnits[self.pluginSettings().temperature_unit()] || self.temperatureUnits.celsius
    })

    self.temperatureUnitSymbol = ko.pureComputed(function () {
      return self.temperatureUnit().symbol
    })

    self.fromCelsius = function (celsius, isInterval) {
      const unit = self.temperatureUnit()
      if (celsius === null || unit === self.temperatureUnits.celsius) return celsius
      return Math.round((celsius * unit.scale + (isInterval ? 0 : unit.offset)) * 10) / 10
    }

    self.toCelsius = function (temperature, isInterval) {
      const unit = self.temperatureUnit()
      if (unit === self.temperatureUnits.celsius) return temperature
      return Math.round((temperature - (isInterval ? 0 : unit.offset)) / unit.scale * 100) / 100
    }

    // ##########
    // ### Settings forms
    // ##########

    self.formKeys = function (form) {
      const keys = []
      const addKey = function (key) {
        const isNew = keys.every(function (added) {
          return added.name !== key.name
        })
        if (isNew) {
          keys.push(key)
        }
      }
      form.forEach(function (field) {
        addKey({
          name: field.name,
          default: field.default,
          empty: field.empty,
          keys: field.nested_item_form === undefined ? null : self.formKeys(field.nested_item_form)
        });
        (field.variants || []).forEach(function (variant) {
          self.formKeys(variant.form).forEach(addKey)
        })
      })
      return keys
    }

    self.newItem = function (keys) {
      const item = {}
      keys.forEach(function (key) {
        item[key.name] = ko.mapping.fromJS(key.default === null ? key.empty : key.default)
      })
      return item
    }

    self.addMissingKeys = function (keys, items) {
      items.forEach(function (item) {
        keys.forEach(function (key) {
          const isList = key.keys !== null
          if (item[key.name] === undefined || (isList && !Array.isArray(ko.unwrap(item[key.name])))) {
            item[key.name] = ko.mapping.fromJS(key.empty)
          }
          if (isList) {
            self.addMissingKeys(key.keys, item[key.name]())
          }
        })
      })
    }

    self.addMissingKeysToSettings = function () {
      Object.keys(self.settingsKeys).forEach(function (listName) {
        const settingsItems = self.pluginSettings()[listName]()
        self.addMissingKeys(self.settingsKeys[listName], settingsItems)
      })
    }

    self.nextIndexId = function (settingsItems) {
      const indexes = settingsItems.map(function (settingsItem) {
        return parseInt(settingsItem.index_id(), 10) || 0
      })
      return indexes.length === 0 ? 1 : Math.max.apply(null, indexes) + 1
    }

    self.addSettingsItem = function (listName, labelPrefix) {
      const settingsItems = self.pluginSettings()[listName]
      const settingsItem = self.newItem(self.settingsKeys[listName])
      settingsItem.index_id(self.nextIndexId(settingsItems()))
      settingsItem.label(labelPrefix + ' ' + settingsItem.index_id())
      self.openSettingsItems.push(settingsItem)
      settingsItems.push(settingsItem)
      return settingsItem
    }

    self.removeSettingsItem = function (listName, settingsItem) {
      showConfirmationDialog({
        message: _.sprintf(gettext('"%(label)s" will be removed.'), { label: _.escape(settingsItem.label()) }),
        proceed: gettext('Remove'),
        onproceed: function () {
          self.pluginSettings()[listName].remove(settingsItem)
          self.openSettingsItems.remove(settingsItem)
        }
      })
    }

    self.isSettingsItemOpen = function (settingsItem) {
      return self.openSettingsItems.indexOf(settingsItem) >= 0
    }

    self.toggleSettingsItem = function (settingsItem) {
      if (self.isSettingsItemOpen(settingsItem)) {
        self.openSettingsItems.remove(settingsItem)
      } else {
        self.openSettingsItems.push(settingsItem)
      }
    }

    self.addAutomation = function () {
      self.addNestedItem(self.addSettingsItem('automations', gettext('Automation')), 'reactions')
    }

    self.addNestedItem = function (automation, listName) {
      const list = ko.utils.arrayFirst(self.settingsKeys.automations, function (key) {
        return key.name === listName
      })
      automation[listName].push(self.newItem(list.keys))
    }

    self.settingsGpioInputs = ko.pureComputed(function () {
      return self.pluginSettings().rpi_inputs().filter(function (item) {
        return item.input_type() === 'gpio'
      })
    })

    self.settingsSensorInputs = ko.pureComputed(function () {
      return self.pluginSettings().rpi_inputs().filter(function (item) {
        return item.input_type() === 'temperature_sensor'
      })
    })

    self.settingsHumiditySensors = ko.pureComputed(function () {
      return self.settingsSensorInputs().filter(function (sensor) {
        return self.measuresHumidity(sensor.temp_sensor_type())
      })
    })

    self.measuresHumidity = function (sensorType) {
      return self.sensorTypesByMeasurementType.humidity.indexOf(sensorType) >= 0
    }

    self.disablePlaceholderOption = function (option, item) {
      if (item === undefined) {
        option.disabled = true
      }
    }

    self.settingsPwmOutputs = ko.pureComputed(function () {
      return self.pluginSettings().rpi_outputs().filter(function (item) {
        return item.output_type() === 'pwm'
      })
    })

    self.findSettingsOutput = function (outputId) {
      return ko.utils.arrayFirst(self.pluginSettings().rpi_outputs(), function (output) {
        return self.isSameId(output.index_id(), outputId)
      })
    }

    self.registerSettingsFields = function (form) {
      form.forEach(function (field) {
        // Register the field
        self.settingsFieldsByPath[field.path] = field

        // Register the form of the nested items of a list
        if (field.nested_item_form !== undefined) {
          self.registerSettingsFields(field.nested_item_form)
        }

        // Register the form of each variant of a field
        ;(field.variants || []).forEach(function (variant) {
          self.registerSettingsFields(variant.form)
        })
      })
    }

    self.linkableSettingsItems = function (fieldPath, item) {
      const field = self.settingsFieldsByPath[fieldPath]

      // Give the sensors that read what the device of a thermostat acts on, for the sensor of the thermostat
      if (field.widget === 'thermostat_sensor') {
        const deviceType = ko.unwrap(item[field.device_type_field])
        const deviceTypes = field.device_types_by_measurement_type
        if (deviceTypes.humidity.indexOf(deviceType) >= 0) return self.settingsHumiditySensors()
        return deviceTypes.temperature.indexOf(deviceType) >= 0 ? self.settingsSensorInputs() : []
      }

      // Give the PWM outputs, for the output of a PWM Linked to Temperature automation
      if (field.widget === 'pwm_output') return self.settingsPwmOutputs()

      // Give the settings items of the kind of the link, for any other link
      return {
        SensorInputId: self.settingsSensorInputs,
        GpioInputId: self.settingsGpioInputs,
        OutputId: self.pluginSettings().rpi_outputs,
        ActionId: self.pluginSettings().actions
      }[field.type]()
    }

    self.settingsOutputType = function (outputId) {
      const output = self.findSettingsOutput(outputId)
      return output ? output.output_type() : ''
    }

    self.settingsThermostatDeviceType = function (outputId) {
      const output = self.findSettingsOutput(outputId)
      return output ? output.temp_ctr_type() : ''
    }

    // ##########
    // ### Invalid settings
    // ##########

    self.isSettingsFieldVisible = function (fieldPath, item) {
      const field = self.settingsFieldsByPath[fieldPath]
      const visibleIf = field.visible_if || {}
      const visibleIfOutputType = field.visible_if_output_type || {}
      return Object.keys(visibleIf).every(function (name) {
        return visibleIf[name].indexOf(ko.unwrap(item[name])) >= 0
      }) && Object.keys(visibleIfOutputType).every(function (name) {
        return visibleIfOutputType[name].indexOf(self.settingsOutputType(ko.unwrap(item[name]))) >= 0
      })
    }

    self.settingsFieldProblem = function (fieldPath, item) {
      const field = self.settingsFieldsByPath[fieldPath]

      // If the field is hidden, there cannot be any problems
      if (!self.isSettingsFieldVisible(fieldPath, item)) return ''

      // Check that the field is set, unless it is optional
      const value = ko.unwrap(item[field.name])
      if (value === '' || value === null || value === undefined || (Array.isArray(value) && value.length === 0)) {
        return field.optional ? '' : gettext('Cannot be empty.')
      }

      // Check the type, the linked settings item and the choices
      const text = String(value).trim()
      const number = field.type === 'HexInt' ? parseInt(text, 16) : Number(text)
      const isNumberText = /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(text)
      const isNotOfType = {
        int: !isNumberText || !Number.isInteger(number),
        float: !isNumberText || !isFinite(number),
        HexInt: !/^(0x)?[0-9a-f]+$/i.test(text),
        Rgb: !/^#[0-9a-f]{6}$/i.test(text),
        TimeOfDay: !/^([01]?\d|2[0-3]):[0-5]?\d$/.test(text)
      }
      const typeProblems = {
        int: gettext('Must be a whole number.'),
        float: gettext('Must be a number.'),
        HexInt: gettext('Must be a hexadecimal number.'),
        Rgb: gettext('Must be a color.'),
        TimeOfDay: gettext('Must be a time of day.')
      }
      if (isNotOfType[field.type]) return typeProblems[field.type]
      if (['SensorInputId', 'GpioInputId', 'OutputId', 'ActionId'].indexOf(field.type) >= 0) {
        const isLinked = self.linkableSettingsItems(fieldPath, item).some(function (linkable) {
          return self.isSameId(linkable.index_id(), value)
        })
        return isLinked ? '' : gettext('Must be one of the choices.')
      }
      if (field.choices && !field.choices.some(function (choice) { return String(choice[0]) === text })) {
        return gettext('Must be one of the choices.')
      }

      // Check the limits
      const isTemperature = ['temperature', 'temperature_interval'].indexOf(field.widget) >= 0
      const shownLimit = function (limit) {
        if (!isTemperature) return limit
        return self.fromCelsius(limit, field.widget === 'temperature_interval') + ' ' + self.temperatureUnitSymbol()
      }
      if (field.min_value !== null && number < field.min_value) {
        return _.sprintf(gettext('Must be at least %(limit)s.'), { limit: shownLimit(field.min_value) })
      }
      if (field.max_value !== null && number > field.max_value) {
        return _.sprintf(gettext('Must be at most %(limit)s.'), { limit: shownLimit(field.max_value) })
      }
      return ''
    }

    self.isSettingsFieldInvalid = function (fieldPath, item) {
      return self.settingsFieldProblem(fieldPath, item) !== '' ||
        self.unmetRequirementMessages(fieldPath, item).length > 0
    }

    self.isSettingsInvalid = function (listPath, item) {
      // Check each field of a form, and the forms it contains
      const isFormInvalid = function (form, item) {
        return form.some(function (field) {
          // Check the settings of each nested item of a list
          if (field.nested_item_form !== undefined) {
            return item[field.name]().some(function (nestedItem) {
              return isFormInvalid(field.nested_item_form, nestedItem)
            })
          }

          // Check any other field, and the form of its chosen variant, if it has variants
          const variant = (field.variants || []).filter(function (variant) {
            return String(variant.value) === String(ko.unwrap(item[field.name]))
          })[0]
          return self.isSettingsFieldInvalid(field.path, item) ||
            (variant !== undefined && isFormInvalid(variant.form, item))
        })
      }
      const listField = self.settingsFieldsByPath[listPath]
      return isFormInvalid(listField.settings_item_form || listField.nested_item_form, item)
    }

    self.reportInvalidSettingsItems = function () {
      // Find the settings items that are not valid, in every settings list, by their kind and id
      const kindByListName = {
        rpi_inputs: gettext('Input'),
        rpi_outputs: gettext('Output'),
        actions: gettext('Action'),
        automations: gettext('Automation')
      }
      const invalidSettingsItemNames = []
      Object.keys(kindByListName).forEach(function (listName) {
        self.pluginSettings()[listName]().forEach(function (settingsItem) {
          if (self.isSettingsInvalid(listName, settingsItem)) {
            invalidSettingsItemNames.push(kindByListName[listName] + ' ' + ko.unwrap(settingsItem.index_id))
          }
        })
      })

      // Add the saved settings items with unmet requirements
      self.settingsItemsWithUnmetRequirements().forEach(function (settingsItem) {
        const settingsItemName = kindByListName[settingsItem.settings_list] + ' ' + settingsItem.id
        if (invalidSettingsItemNames.indexOf(settingsItemName) < 0) invalidSettingsItemNames.push(settingsItemName)
      })

      // Check if the invalid settings items changed
      const changed = invalidSettingsItemNames.join(', ') !== self.invalidSettingsItemNames().join(', ')

      // Show the names in the alert of the tab
      self.invalidSettingsItemNames(invalidSettingsItemNames)

      // Create a new alert or update the current one
      const invalidSettingsAlert = $('#enclosure-invalid-settings-alert')
      if (!changed) return
      if (self.invalidSettingsNotification !== null) self.invalidSettingsNotification.remove()
      self.invalidSettingsNotification = invalidSettingsItemNames.length && invalidSettingsAlert.length
        ? self.notify(invalidSettingsAlert.text(), 'error', { hide: false })
        : null
    }

    // ##########
    // ### Sensor tests
    // ##########

    self.isSensorTestRunning = function () {
      const test = self.lastSensorTest()
      return test !== null && test.running
    }

    self.isSensorTestRunningOn = function (input) {
      const test = self.lastSensorTest()
      return test !== null && test.running && test.input === input
    }

    self.endedSensorTestOf = function (input) {
      const test = self.lastSensorTest()
      return test !== null && !test.running && test.input === input ? test : null
    }

    // Clear the last sensor test as soon as a setting of its input changes
    ko.computed(function () {
      const test = self.lastSensorTest()
      if (test !== null && JSON.stringify(ko.mapping.toJS(test.input)) !== test.settingsJson) self.lastSensorTest(null)
    })

    self.testSensor = function (input) {
      // Prepare the test
      const inputSettings = ko.mapping.toJS(input)
      const test = {
        input,
        settingsJson: JSON.stringify(inputSettings),
        id: null,
        pushedOutcomes: {},
        running: true,
        message: '',
        isError: false
      }
      self.lastSensorTest(test)

      // Run the test
      OctoPrint.postJson(self.buildPluginUrl('inputs/sensor-test'), { settings: inputSettings })
        .done(function (response) {
          test.id = response.test_id
          self.showSensorTestOutcome(test)
        })
        .fail(function (response) {
          const errors = (response.responseJSON && response.responseJSON.errors) || [gettext('The request failed.')]
          self.endSensorTest(test, errors.join(' '), true)
        })

      // Give up if there is no response
      setTimeout(function () {
        self.endSensorTest(test, gettext('No answer from the plugin.'), true)
      }, SENSOR_TEST_TIMEOUT_MS)
    }

    self.receiveSensorTestOutcome = function (outcome) {
      const test = self.lastSensorTest()
      if (test === null || !test.running) return

      test.pushedOutcomes[outcome.test_id] = outcome
      self.showSensorTestOutcome(test)
    }

    self.showSensorTestOutcome = function (test) {
      // Wait for both the id of the test and its outcome
      const outcome = test.pushedOutcomes[test.id]
      if (outcome === undefined) return

      // Show the outcome
      const values = []
      if (outcome.temperature !== null) {
        values.push(self.fromCelsius(outcome.temperature) + ' ' + self.temperatureUnitSymbol())
      }
      if (outcome.humidity !== null) values.push(outcome.humidity + ' %')
      if (outcome.air_quality !== null) {
        values.push(_.sprintf(gettext('air quality %(value)s'), { value: outcome.air_quality }))
      }
      const message = outcome.error !== null ? outcome.error : values.join(' · ') || gettext('The sensor gave no values.')
      self.endSensorTest(test, message, outcome.error !== null)
    }

    self.endSensorTest = function (test, message, isError) {
      if (self.lastSensorTest() !== test || !test.running) return

      test.running = false
      test.message = message
      test.isError = isError
      self.lastSensorTest.valueHasMutated()
    }

    // ##########
    // ### Requirements
    // ##########

    self.checkRequirements = function () {
      const settings = self.pluginSettings()
      const requirementsCheckBody = {
        settings_lists: _.mapValues(self.settingsKeys, function (_keys, listName) {
          return ko.mapping.toJS(settings[listName])
        })
      }
      OctoPrint.postJson(self.buildPluginUrl('requirements/check'), requirementsCheckBody)
        .done(function (unmetRequirements) {
          self.lastRequirementsCheck({ body: requirementsCheckBody, unmetRequirements })
        })
    }

    self.unmetRequirementMessages = function (fieldPath, settingsItem) {
      // Find the settings list and the field name
      const pathParts = fieldPath.split('.')
      const settingsList = pathParts[0]
      const fieldName = pathParts[pathParts.length - 1]
      const lastRequirementsCheck = self.lastRequirementsCheck()

      // Find the settings item in the last requirements check
      const checkedItem = (lastRequirementsCheck.body.settings_lists[settingsList] || []).find(function (item) {
        return self.isSameId(item.index_id, ko.unwrap(settingsItem.index_id))
      })

      // Stop if the settings item wasn't checked, or its field changed since
      if (checkedItem === undefined || checkedItem[fieldName] !== ko.unwrap(settingsItem[fieldName])) return []

      // Build the messages of the unmet requirements of the field
      return lastRequirementsCheck.unmetRequirements.filter(function (requirement) {
        return requirement.settings_list === settingsList && requirement.type_field === fieldName &&
          self.isSameId(requirement.id, checkedItem.index_id)
      }).map(function (requirement) {
        const values = _.mapValues(requirement.message_values, function (value) { return _.escape(String(value)) })
        return _.sprintf(gettext(requirement.message_template), values)
      })
    }

    // ##########
    // ### Runtime state
    // ##########

    self.newInputState = function () {
      return {
        temperature: ko.observable(null),
        humidity: ko.observable(null)
      }
    }

    self.newOutputState = function () {
      const state = {
        on: ko.observable(false),
        duty_cycle: ko.observable(0),
        typed_duty_cycle: ko.observable(''),
        color: ko.observable('#000000'),
        typed_color: ko.observable(''),
        target: ko.observable(null),
        typed_target: ko.observable(''),
        measurement: ko.observable(null)
      }
      state.shown_color = ko.pureComputed({
        read: function () {
          return state.typed_color() || state.color()
        },
        write: state.typed_color
      })
      return state
    }

    self.newAutomationState = function (automation) {
      return {
        enabled: ko.observable(automation.enabled())
      }
    }

    self.attachStates = function (settingsItems, states, newState) {
      const kept = {}
      const wrapped = settingsItems.map(function (settingsItem) {
        const indexId = settingsItem.index_id()
        kept[indexId] = states[indexId] || newState(settingsItem)
        return $.extend({}, settingsItem, kept[indexId])
      })
      return { states: kept, settingsItems: wrapped }
    }

    self.loadSettingsItems = function () {
      const settings = self.pluginSettings()
      const inputs = self.attachStates(settings.rpi_inputs(), self.inputStates, self.newInputState)
      const outputs = self.attachStates(settings.rpi_outputs(), self.outputStates, self.newOutputState)
      const automations = self.attachStates(settings.automations(), self.automationStates, self.newAutomationState)
      self.inputStates = inputs.states
      self.outputStates = outputs.states
      self.automationStates = automations.states
      self.inputs(inputs.settingsItems)
      self.outputs(outputs.settingsItems)
      self.actions(settings.actions())
      self.automations(automations.settingsItems)
    }

    self.applyState = function (data) {
      const states = { inputs: self.inputStates, outputs: self.outputStates, automations: self.automationStates }
      Object.keys(states).forEach(function (kind) {
        (data[kind] || []).forEach(function (settingsItem) {
          const state = states[kind][settingsItem.id] || {}
          Object.keys(state).forEach(function (key) {
            if (Object.prototype.hasOwnProperty.call(settingsItem, key)) {
              state[key](settingsItem[key])
            }
          })
        })
      })
    }

    self.refreshState = function () {
      // Without the status permission, forget the settings items with unmet requirements
      if (!self.hasStatusPermission()) {
        self.settingsItemsWithUnmetRequirements([])
        self.reportInvalidSettingsItems()
        return
      }

      // Get the state of each kind, unless a push brought a newer one meanwhile
      Object.keys(self.pushCounts).forEach(function (kind) {
        const pushCount = self.pushCounts[kind]
        OctoPrint.get(self.buildPluginUrl(kind)).done(function (settingsItems) {
          if (self.pushCounts[kind] !== pushCount) {
            return
          }
          const data = {}
          data[kind] = settingsItems
          self.applyState(data)
        })
      })

      // Get the saved settings items with unmet requirements, unless a push brought newer ones meanwhile, and report
      // the settings items that are not valid
      const unmetRequirementsPushCount = self.unmetRequirementsPushCount
      OctoPrint.get(self.buildPluginUrl('requirements/unmet'))
        .done(function (settingsItems) {
          if (self.unmetRequirementsPushCount === unmetRequirementsPushCount) {
            self.settingsItemsWithUnmetRequirements(settingsItems)
          }
        })
        .always(self.reportInvalidSettingsItems)
    }

    // ##########
    // ### Tab and navbar
    // ##########

    self.sensorInputs = ko.pureComputed(function () {
      return self.inputs().filter(function (item) {
        return item.input_type() === 'temperature_sensor'
      })
    })

    self.navbarSensorInputs = ko.pureComputed(function () {
      return self.sensorInputs().filter(function (item) {
        return item.temp_sensor_navbar()
      })
    })

    self.navbarItems = ko.pureComputed(function () {
      const outputs = self.outputs().filter(function (item) {
        return item.output_type() === 'regular' && item.show_on_navbar()
      })
      const actions = self.actions().filter(function (item) {
        return item.action_type() !== '' && item.show_on_navbar()
      })
      return outputs.concat(actions)
    })

    self.navbarItemType = function (item) {
      return ko.unwrap(item.output_type || item.action_type)
    }

    self.tabSensorTableRows = ko.pureComputed(function () {
      const rows = []
      self.sensorInputs().forEach(function (sensor) {
        const thermostats = self.linkedThermostats(sensor.index_id());
        (thermostats.length ? thermostats : [null]).forEach(function (thermostat, index) {
          rows.push({ sensor, thermostat, first: index === 0, rowspan: Math.max(thermostats.length, 1) })
        })
      })
      return rows
    })

    self.tabOutputs = ko.pureComputed(function () {
      return self.outputs().filter(function (item) {
        return item.output_type() !== '' && !item.hide_btn_ui()
      })
    })

    self.tabActions = ko.pureComputed(function () {
      return self.actions().filter(function (item) {
        return item.action_type() !== '' && !item.hide_btn_ui()
      })
    })

    self.tabFilamentRunoutAutomations = ko.pureComputed(function () {
      return self.automations().filter(function (item) {
        return item.automation_type() === 'filament_runout' && item.input() !== '' && item.show_in_tab()
      })
    })

    self.tabOtherAutomations = ko.pureComputed(function () {
      return self.automations().filter(function (item) {
        return item.show_in_tab() && item.automation_type() !== 'filament_runout' && self.controlledOutputIds(item).length !== 1
      })
    })

    self.hasEnabledPwmTemperatureLinked = function (outputId) {
      return self.automations().some(function (automation) {
        return automation.automation_type() === 'pwm_temperature_linked' && self.isSameId(automation.output(), outputId) && automation.enabled()
      })
    }

    self.isTurnedOffAtPrintEnd = function (outputId) {
      return ['PrintDone', 'PrintFailed'].every(function (eventName) {
        return self.automations().some(function (automation) {
          return automation.automation_type() === 'rule' && automation.enabled() && automation.trigger_type() === 'octoprint_event' &&
            automation.octoprint_events().indexOf(eventName) >= 0 &&
            automation.reactions().some(function (reaction) {
              return reaction.reaction_type() === 'output_control' && self.isSameId(reaction.controlled_io(), outputId) &&
                reaction.controlled_io_set_state() === 'off'
            })
        })
      })
    }

    self.controlledOutputIds = function (automation) {
      let outputIds = []
      if (automation.automation_type() === 'pwm_temperature_linked' || automation.automation_type() === 'on_off_cycle') {
        outputIds = [automation.output()]
      } else if (automation.automation_type() === 'rule') {
        outputIds = automation.reactions().filter(function (reaction) {
          return reaction.reaction_type() === 'output_control'
        }).map(function (reaction) {
          return reaction.controlled_io()
        })
      }
      return outputIds.filter(function (outputId, index) {
        return outputIds.indexOf(outputId) === index && self.outputs().some(function (output) {
          return self.isSameId(output.index_id(), outputId)
        })
      })
    }

    self.tabAutomationsOfOutput = function (outputId) {
      return self.automations().filter(function (automation) {
        const outputIds = self.controlledOutputIds(automation)
        return automation.show_in_tab() && outputIds.length === 1 && self.isSameId(outputIds[0], outputId)
      })
    }

    self.linkedThermostats = function (sensorId) {
      return self.outputs().filter(function (item) {
        return self.isSameId(item.linked_temp_sensor(), sensorId) && item.output_type() === 'temp_hum_control'
      })
    }

    self.hasAnySensorWithHumidity = function () {
      return self.sensorInputs().some(function (sensor) {
        return self.measuresHumidity(sensor.temp_sensor_type())
      })
    }

    self.hasAnyThermostat = function () {
      return self.outputs().some(function (output) {
        return output.output_type() === 'temp_hum_control'
      })
    }

    self.measurementSymbol = function (measurement) {
      const symbols = { temperature: self.temperatureUnitSymbol(), humidity: '%' }
      return symbols[measurement] || ''
    }

    self.shownTarget = function (thermostat) {
      const target = thermostat.target()
      if (target === null) return gettext('off')
      return thermostat.measurement() === 'temperature' ? self.fromCelsius(target) : target
    }

    self.shownDutyCycle = function (dutyCycle) {
      return dutyCycle === 0 ? gettext('off') : dutyCycle
    }

    // ##########
    // ### Commands
    // ##########

    self.patchOutput = function (output, body) {
      return OctoPrint.patchJson(self.buildPluginUrl('outputs/' + output.index_id()), body).fail(self.notifyRequestError)
    }

    self.turnOffThermostat = function (thermostat) {
      self.patchOutput(thermostat, { target: null })
    }

    self.toggleOutput = function (output) {
      self.patchOutput(output, { on: !output.on() })
    }

    self.setDutyCycle = function (output) {
      self.patchOutput(output, { duty_cycle: Number(output.typed_duty_cycle()) }).done(function () {
        output.typed_duty_cycle('')
      })
    }

    self.setColor = function (output) {
      self.patchOutput(output, { color: output.shown_color() }).done(function () {
        output.typed_color('')
      })
    }

    self.setTarget = function (thermostat, form) {
      $(form).find('input').blur()

      const typed = Number(thermostat.typed_target())
      const target = thermostat.measurement() === 'temperature' ? self.toCelsius(typed) : typed
      self.patchOutput(thermostat, { target }).done(function () {
        thermostat.typed_target('')
      })
    }

    self.runAction = function (action) {
      OctoPrint.post(self.buildPluginUrl('actions/' + action.index_id() + '/run')).fail(self.notifyRequestError)
    }

    self.toggleAutomation = function (automation) {
      OctoPrint.patchJson(self.buildPluginUrl('automations/' + automation.index_id()), { enabled: !automation.enabled() })
        .fail(self.notifyRequestError)
    }

    // ##########
    // ### OctoPrint callbacks
    // ##########

    self.onBeforeBinding = function () {
      // Read the sensor types and the temperature units that the backend puts in the page
      self.sensorTypesByMeasurementType = JSON.parse($('#enclosure-sensor-types-by-measurement-type').text())
      self.temperatureUnits = JSON.parse($('#enclosure-temperature-units').text())

      // Read the settings forms, and register the keys, the fields and the forms of each settings list
      const forms = JSON.parse($('#enclosure-settings-forms').text())
      Object.keys(forms).forEach(function (listName) {
        self.settingsKeys[listName] = self.formKeys(forms[listName])
        self.settingsFieldsByPath[listName] = { path: listName, settings_item_form: forms[listName] }
        self.registerSettingsFields(forms[listName])
      })

      // Add the keys missing from the settings items and load them, now and every time a settings list changes
      self.addMissingKeysToSettings()
      self.loadSettingsItems()
      Object.keys(self.settingsKeys).forEach(function (listName) {
        self.pluginSettings()[listName].subscribe(self.addMissingKeysToSettings)
        self.pluginSettings()[listName].subscribe(self.loadSettingsItems)
      })

      // Mask or unmask a secret field when its reveal button is clicked
      $('#settings_plugin_enclosure').on('click', 'button[data-toggle="reveal"]', function () {
        const button = $(this)
        const input = $(button.data('target'))
        const isPassword = input.attr('type') === 'password'
        input.attr('type', isPassword ? 'text' : 'password')
        button.find('i').toggleClass('fa-eye fa-eye-slash')
        button.attr('title', isPassword ? gettext('Hide') : gettext('Show'))
      })
    }

    self.onSettingsBeforeSave = function () {
      self.reportInvalidSettingsItems()
    }

    self.onStartupComplete = function () {
      const gpioAlert = $('.enclosure-gpio-alert').first()
      if (gpioAlert.length) {
        self.notify(gpioAlert.text(), 'error', { hide: false })
      }

      // Get the runtime state, and report the settings items that are not valid
      self.refreshState()
    }

    self.onUserPermissionsChanged = self.onUserLoggedIn = self.onUserLoggedOut = self.onServerReconnect = self.refreshState

    self.onSettingsShown = function () {
      // Close the cards of the settings items, and reset the last sensor test
      self.openSettingsItems.removeAll()
      self.lastSensorTest(null)

      // Check the requirements now, and every few seconds
      clearInterval(self.requirementsCheckTimer)
      self.checkRequirements()
      self.requirementsCheckTimer = setInterval(self.checkRequirements, REQUIREMENTS_CHECK_INTERVAL_MS)

      // Check the requirements again shortly after the settings items change
      if (self.requirementsRecheckSubscription !== null) self.requirementsRecheckSubscription.dispose()
      self.requirementsRecheckSubscription = ko.pureComputed(function () {
        const settings = self.pluginSettings()
        return _.mapValues(self.settingsKeys, function (_keys, listName) { return ko.mapping.toJS(settings[listName]) })
      }).extend({ rateLimit: { timeout: REQUIREMENTS_RECHECK_DELAY_MS, method: 'notifyWhenChangesStop' } })
        .subscribe(self.checkRequirements)
    }

    self.onSettingsHidden = function () {
      // Stop checking the requirements, and forget the last requirements check
      clearInterval(self.requirementsCheckTimer)
      self.requirementsCheckTimer = null
      if (self.requirementsRecheckSubscription !== null) self.requirementsRecheckSubscription.dispose()
      self.requirementsRecheckSubscription = null
      self.lastRequirementsCheck({ body: { settings_lists: {} }, unmetRequirements: [] })

      // Get the runtime state again, for the settings that may have been saved
      self.refreshState()
    }

    self.onDataUpdaterPluginMessage = function (plugin, data) {
      if (plugin !== 'enclosure') {
        return
      }

      if (data.sensor_test) {
        self.receiveSensorTestOutcome(data.sensor_test)
        return
      }

      if (data.unmet_requirements) {
        self.unmetRequirementsPushCount++
        self.settingsItemsWithUnmetRequirements(data.unmet_requirements)
        self.reportInvalidSettingsItems()
        return
      }

      Object.keys(self.pushCounts).forEach(function (kind) {
        if (Object.prototype.hasOwnProperty.call(data, kind)) {
          self.pushCounts[kind]++
        }
      })
      self.applyState(data)

      if (data.is_msg) {
        self.notify(data.msg, data.msg_type)
      }
    }
  }

  // ##########
  // ### Registration
  // ##########

  OCTOPRINT_VIEWMODELS.push({
    construct: EnclosureViewModel,
    dependencies: ['settingsViewModel', 'loginStateViewModel', 'accessViewModel', 'printerStateViewModel'],
    elements: ['#tab_plugin_enclosure', '#tab_plugin_enclosure_link', '#settings_plugin_enclosure', '#navbar_plugin_enclosure_1', '#navbar_plugin_enclosure_2']
  })
})
